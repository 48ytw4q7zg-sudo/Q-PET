using System.Net.Http.Headers;
using System.Text;
using System.Text.Json;

namespace QPet.Integration;

internal sealed record AstrBotToolResult(bool Ok, string Text, string? Error = null);

// AstrBot's full Agent endpoint always speaks SSE, including when the model's
// streaming flag is false. Reasoning and tool payloads are never QQ reply text.
internal sealed class AstrBotAgentClient(HttpClient client)
{
    internal async Task<AstrBotToolResult> ExecuteAsync(string baseUrl, string apiKey, string keyId,
        string sessionId, string configId, string message, CancellationToken cancellationToken)
    {
        var root = CooperationOptions.LoopbackRoot(baseUrl, "AstrBot Agent");
        if (string.IsNullOrWhiteSpace(apiKey) || string.IsNullOrWhiteSpace(keyId)) return new(false, "", "AstrBot Agent 密钥尚未配置。");
        if (string.IsNullOrWhiteSpace(sessionId) || sessionId.Length > 128 || message.Length > 32000) throw new InvalidDataException("AstrBot 请求参数无效。");
        using var timeout = CancellationTokenSource.CreateLinkedTokenSource(cancellationToken);
        timeout.CancelAfter(TimeSpan.FromMinutes(3));
        using var request = new HttpRequestMessage(HttpMethod.Post, new Uri(root, "api/v1/chat"));
        request.Headers.Authorization = new AuthenticationHeaderValue("Bearer", apiKey);
        request.Headers.Accept.Add(new("text/event-stream"));
        request.Content = new StringContent(JsonSerializer.Serialize(new
        {
            username = "api_key:" + keyId, session_id = sessionId,
            config_id = string.IsNullOrWhiteSpace(configId) ? "default" : configId, message,
            flags = new { enable_streaming = true, enable_reasoning = false, enable_inline_genui = false }
        }), Encoding.UTF8, "application/json");
        try
        {
            using var response = await client.SendAsync(request, HttpCompletionOption.ResponseHeadersRead, timeout.Token);
            if (!response.IsSuccessStatusCode) return new(false, "", "AstrBot HTTP " + (int)response.StatusCode);
            if (response.Content.Headers.ContentType?.MediaType != "text/event-stream")
            {
                // Upstream business errors use JSON with status=error and HTTP 200.
                // Do not leak arbitrary returned content (which may include config).
                return new(false, "", "AstrBot 未接受 Agent 请求，请检查专用配置和 OpenAPI chat 权限。");
            }
            await using var stream = await response.Content.ReadAsStreamAsync(timeout.Token);
            var result = await ReadEventsAsync(stream, timeout.Token);
            if (!result.Ok) await StopAsync(root, apiKey, sessionId);
            return result;
        }
        catch (OperationCanceledException)
        {
            var stopped = await StopAsync(root, apiKey, sessionId);
            return new(false, "", stopped ? "AstrBot 任务已取消并请求停止。" : "AstrBot 请求已取消；后台任务停止未获确认，不会自动重试。");
        }
        catch (Exception e) when (e is IOException or HttpRequestException or JsonException or InvalidDataException)
        {
            // A broken SSE connection does not stop the Agent or undo its tools.
            await StopAsync(root, apiKey, sessionId);
            return new(false, "", "AstrBot 响应中断（" + e.GetType().Name + "）；不会自动重试工具。");
        }
    }

    private async Task<bool> StopAsync(Uri root, string apiKey, string sessionId)
    {
        using var timeout = new CancellationTokenSource(TimeSpan.FromSeconds(5));
        using var request = new HttpRequestMessage(HttpMethod.Post, new Uri(root, "api/v1/chat/sessions/" + Uri.EscapeDataString(sessionId) + "/stop"));
        request.Headers.Authorization = new AuthenticationHeaderValue("Bearer", apiKey);
        try
        {
            using var response = await client.SendAsync(request, HttpCompletionOption.ResponseHeadersRead, timeout.Token);
            if (!response.IsSuccessStatusCode) return false;
            await using var stream = await response.Content.ReadAsStreamAsync(timeout.Token);
            var bytes = new byte[16385];
            var count = 0;
            while (count < bytes.Length)
            {
                var read = await stream.ReadAsync(bytes.AsMemory(count), timeout.Token);
                if (read == 0) break;
                count += read;
            }
            if (count >= bytes.Length) return false;
            using var body = JsonDocument.Parse(bytes.AsMemory(0, count));
            return body.RootElement.TryGetProperty("status", out var status) && status.GetString() == "ok";
        }
        catch (Exception e) when (e is OperationCanceledException or HttpRequestException or IOException or JsonException) { return false; }
    }

    internal static async Task<AstrBotToolResult> ReadEventsAsync(Stream stream, CancellationToken cancellationToken)
    {
        using var reader = new StreamReader(stream, Encoding.UTF8, true, 4096, leaveOpen: true);
        var frame = new StringBuilder();
        var pending = new StringBuilder();
        var output = new StringBuilder();
        var total = 0;
        var ended = false;
        string? error = null;
        void FlushText()
        {
            if (pending.Length == 0) return;
            output.Append(pending);
            pending.Clear();
        }
        void ParseFrame()
        {
            if (frame.Length == 0) return;
            var data = frame.ToString();
            frame.Clear();
            if (data.Trim() == "[DONE]") { ended = true; FlushText(); return; }
            using var doc = JsonDocument.Parse(data, new() { MaxDepth = 32 });
            var value = doc.RootElement;
            if (value.ValueKind != JsonValueKind.Object) throw new JsonException("SSE event is not an object.");
            var type = value.TryGetProperty("type", out var t) ? t.GetString() : "";
            var chain = value.TryGetProperty("chain_type", out var c) && c.ValueKind == JsonValueKind.String ? c.GetString() : "";
            if (type == "error") { error = "AstrBot Agent 执行失败，请查看组件日志。"; return; }
            if (chain is "reasoning" or "tool_call" or "tool_call_result" or "agent_stats") { FlushText(); return; }
            if (type == "plain")
            {
                var text = value.TryGetProperty("data", out var d) && d.ValueKind == JsonValueKind.String ? d.GetString() ?? "" : "";
                var streaming = value.TryGetProperty("streaming", out var s) && s.ValueKind == JsonValueKind.True;
                if (!streaming) pending.Clear();
                pending.Append(text);
            }
            // 'complete' is a delimiter/summary, not another output delta.
            if (type is "complete" or "end") FlushText();
            if (type == "end") ended = true;
        }
        while (await reader.ReadLineAsync(cancellationToken) is { } line)
        {
            total += line.Length;
            if (total > 2 * 1024 * 1024 || line.Length > 256 * 1024) throw new InvalidDataException("AstrBot SSE 响应过大。");
            if (line.Length == 0)
            {
                ParseFrame();
                if (error is not null || ended) break;
            }
            else if (line.StartsWith("data:", StringComparison.Ordinal))
            {
                if (frame.Length > 0) frame.Append('\n');
                frame.Append(line.AsSpan(5).TrimStart());
            }
        }
        ParseFrame();
        if (error is not null) return new(false, "", error);
        if (!ended) return new(false, "", "AstrBot 响应未收到结束事件，不能确认任务完成。");
        var result = output.ToString().Trim();
        if (result.Length == 0) return new(false, "", "AstrBot 已结束任务，但未返回可显示的正文。");
        if (result.Length > 32000) return new(false, "", "AstrBot 正文超过协作消息长度限制。");
        return new(true, result);
    }
}
