using System.Net.Http.Headers;
using System.Text;
using System.Text.Json;
using System.Text.Json.Nodes;

namespace QPet.Integration;

internal sealed record AstrBotToolResult(bool Ok, string Text, string? Error = null, JsonArray? Segments = null);

// AstrBot's full Agent endpoint always speaks SSE, including when the model's
// streaming flag is false. Reasoning and tool payloads are never QQ reply text.
internal sealed class AstrBotAgentClient(HttpClient client)
{
    internal async Task<AstrBotToolResult> ExecuteAsync(string baseUrl, string apiKey, string keyId,
        string sessionId, string configId, string message, CancellationToken cancellationToken, JsonArray? inputSegments = null)
    {
        var root = CooperationOptions.LoopbackRoot(baseUrl, "AstrBot Agent");
        if (string.IsNullOrWhiteSpace(apiKey) || string.IsNullOrWhiteSpace(keyId)) return new(false, "", "AstrBot Agent 密钥尚未配置。");
        if (string.IsNullOrWhiteSpace(sessionId) || sessionId.Length > 128 || message.Length > 32000) throw new InvalidDataException("AstrBot 请求参数无效。");
        using var timeout = CancellationTokenSource.CreateLinkedTokenSource(cancellationToken);
        timeout.CancelAfter(TimeSpan.FromMinutes(3));
        var started = false;
        try
        {
            var payload = await MessageAsync(root, apiKey, message, inputSegments, timeout.Token);
            using var request = new HttpRequestMessage(HttpMethod.Post, new Uri(root, "api/v1/chat"));
            request.Headers.Authorization = new AuthenticationHeaderValue("Bearer", apiKey);
            request.Headers.Accept.Add(new("text/event-stream"));
            request.Content = new StringContent(JsonSerializer.Serialize(new
            {
                username = "api_key:" + keyId, session_id = sessionId,
                config_id = string.IsNullOrWhiteSpace(configId) ? "default" : configId, message = payload,
                flags = new { enable_streaming = true, enable_reasoning = false, enable_inline_genui = false }
            }), Encoding.UTF8, "application/json");
            started = true;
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
            return result.Ok ? await ResolveAttachmentsAsync(root, apiKey, result, timeout.Token) : result;
        }
        catch (OperationCanceledException)
        {
            var stopped = !started || await StopAsync(root, apiKey, sessionId);
            return new(false, "", stopped ? "AstrBot 任务已取消并请求停止。" : "AstrBot 请求已取消；后台任务停止未获确认，不会自动重试。");
        }
        catch (Exception e) when (e is IOException or HttpRequestException or JsonException or InvalidDataException or InvalidOperationException or KeyNotFoundException)
        {
            // A broken SSE connection does not stop the Agent or undo its tools.
            if (started) await StopAsync(root, apiKey, sessionId);
            return new(false, "", e is InvalidDataException ? e.Message : "AstrBot 响应中断（" + e.GetType().Name + "）；不会自动重试工具。");
        }
    }

    private async Task<object> MessageAsync(Uri root, string key, string text, JsonArray? segments, CancellationToken ct)
    {
        if (segments is null || !segments.Any(s => s?["type"]?.ToString() is "image" or "record" or "video" or "file")) return text;
        var parts = new JsonArray();
        if (!string.IsNullOrWhiteSpace(text)) parts.Add(new JsonObject { ["type"] = "plain", ["text"] = text });
        var total = 0;
        foreach (var s in segments)
        {
            var type = s?["type"]?.ToString();
            if (type is not ("image" or "record" or "video" or "file")) continue;
            var data = s?["data"] as JsonObject ?? throw new InvalidDataException("QQ 媒体段无效。");
            // OneBot receive events often use an opaque file id plus a public URL.
            var source = data["url"]?.ToString();
            if (string.IsNullOrWhiteSpace(source)) source = data["file"]?.ToString() ?? "";
            var bytes = await CooperationMedia.ReadAsync(source, ct);
            total += bytes.Length;
            if (total > CooperationMedia.MaxTotalBytes || parts.Count >= 16) throw new InvalidDataException("输入附件超过数量或 5 MiB 合计限制。");
            var name = CooperationMedia.Name(data["name"]?.ToString(), type);
            var contentType = CooperationMedia.Mime(bytes, type);
            if (name.EndsWith(".bin", StringComparison.Ordinal) && contentType != "application/octet-stream")
                name = type + "." + contentType.Split('/')[1].Replace("mpeg", "mp3");
            using var request = new HttpRequestMessage(HttpMethod.Post, new Uri(root, "api/v1/file"));
            request.Headers.Authorization = new AuthenticationHeaderValue("Bearer", key);
            using var form = new MultipartFormDataContent();
            var content = new ByteArrayContent(bytes);
            content.Headers.ContentType = new MediaTypeHeaderValue(contentType);
            form.Add(content, "file", name); request.Content = form;
            using var response = await client.SendAsync(request, HttpCompletionOption.ResponseHeadersRead, ct);
            if (!response.IsSuccessStatusCode) throw new InvalidDataException("AstrBot 附件上传失败，HTTP " + (int)response.StatusCode + "；请检查专用密钥的 file 权限。");
            var body = JsonNode.Parse(await CooperationMedia.ReadBoundedAsync(response.Content, 65536, ct));
            var attachment = body?["data"]?["attachment_id"]?.ToString();
            if (body?["status"]?.ToString() != "ok" || string.IsNullOrEmpty(attachment) || attachment.Length > 128)
                throw new InvalidDataException("AstrBot 未接纳上传附件，请检查媒体类型和 file 权限。");
            parts.Add(new JsonObject { ["type"] = type, ["attachment_id"] = attachment, ["filename"] = name });
        }
        return parts;
    }

    private async Task<AstrBotToolResult> ResolveAttachmentsAsync(Uri root, string key, AstrBotToolResult result, CancellationToken ct)
    {
        var parts = new JsonArray();
        var total = 0;
        foreach (var part in result.Segments ?? [])
        {
            if (part?["type"]?.ToString() != "astr_attachment") { parts.Add(part?.DeepClone()); continue; }
            var id = part?["data"]?["id"]?.ToString() ?? "";
            var type = part?["data"]?["type"]?.ToString() ?? "";
            if (id.Length is < 1 or > 128 || type is not ("image" or "record" or "video" or "file")) throw new InvalidDataException("AstrBot 附件标识无效。");
            using var request = new HttpRequestMessage(HttpMethod.Get, new Uri(root, "api/v1/file?attachment_id=" + Uri.EscapeDataString(id)));
            request.Headers.Authorization = new AuthenticationHeaderValue("Bearer", key);
            using var response = await client.SendAsync(request, HttpCompletionOption.ResponseHeadersRead, ct);
            if (!response.IsSuccessStatusCode) throw new InvalidDataException("AstrBot 附件下载失败，请检查专用密钥的 file 权限。");
            var bytes = await CooperationMedia.ReadBoundedAsync(response.Content, CooperationMedia.MaxBytes, ct);
            if (response.Content.Headers.ContentType?.MediaType == "application/json")
            {
                try { if (JsonNode.Parse(bytes) is JsonObject envelope && envelope["status"]?.ToString() == "error") throw new InvalidDataException("AstrBot 未能提供输出附件。"); }
                catch (JsonException) { }
            }
            total += bytes.Length;
            if (total > CooperationMedia.MaxTotalBytes || bytes.Length == 0) throw new InvalidDataException("AstrBot 输出附件为空或合计超过 5 MiB。");
            var data = new JsonObject { ["file"] = "base64://" + Convert.ToBase64String(bytes) };
            if (type == "file") data["name"] = CooperationMedia.Name(response.Content.Headers.ContentDisposition?.FileNameStar ?? response.Content.Headers.ContentDisposition?.FileName?.Trim('"'), type);
            parts.Add(new JsonObject { ["type"] = type, ["data"] = data });
        }
        return result with { Segments = parts };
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
        var segments = new JsonArray();
        var mediaEvents = 0;
        var attachmentEvents = 0;
        var attachmentIds = new HashSet<string>(StringComparer.Ordinal);
        var total = 0;
        var ended = false;
        string? error = null;
        void FlushText()
        {
            if (pending.Length == 0) return;
            output.Append(pending);
            var text = pending.ToString();
            for (var offset = 0; offset < text.Length; offset += 12000)
                segments.Add(new JsonObject { ["type"] = "text", ["data"] = new JsonObject { ["text"] = text.Substring(offset, Math.Min(12000, text.Length - offset)) } });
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
            if (type is "image" or "record" or "video" or "file") { FlushText(); mediaEvents++; return; }
            if (type == "attachment_saved")
            {
                FlushText();
                var attachment = value.GetProperty("data");
                var id = attachment.GetProperty("id").GetString() ?? "";
                var kind = attachment.GetProperty("type").GetString() ?? "";
                if (id.Length is < 1 or > 128 || kind is not ("image" or "record" or "file" or "video")) throw new InvalidDataException("AstrBot 附件事件无效。");
                if (attachmentIds.Add(id))
                {
                    attachmentEvents++;
                    segments.Add(new JsonObject { ["type"] = "astr_attachment", ["data"] = new JsonObject { ["id"] = id, ["type"] = kind } });
                }
                return;
            }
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
        if (mediaEvents > attachmentEvents) return new(false, "", "AstrBot 输出的附件未完成保存，不能确认媒体结果。");
        if (result.Length == 0 && attachmentIds.Count == 0) return new(false, "", "AstrBot 已结束任务，但未返回可显示的正文或附件。");
        if (result.Length > 32000) return new(false, "", "AstrBot 正文超过协作消息长度限制。");
        if (segments.Count > 64 || attachmentIds.Count > 16) return new(false, "", "AstrBot 输出消息段过多。");
        return new(true, result, Segments: segments);
    }
}
