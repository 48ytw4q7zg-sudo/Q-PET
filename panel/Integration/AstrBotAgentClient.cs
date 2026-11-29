using System.Net.Http.Headers;
using System.Text;
using System.Text.Json;

namespace QPet.Integration;

internal sealed record AstrBotToolResult(bool Ok, string Text, string? Error = null);

// Calls AstrBot's complete Agent API, not its raw model-completion endpoint.
internal sealed class AstrBotAgentClient(HttpClient client)
{
    internal async Task<AstrBotToolResult> ExecuteAsync(string baseUrl, string apiKey, string keyId,
        string sessionId, string configId, string message, CancellationToken cancellationToken)
    {
        if (!Uri.TryCreate(baseUrl, UriKind.Absolute, out var root) || root.Scheme != Uri.UriSchemeHttp ||
            !root.Host.Equals("127.0.0.1", StringComparison.Ordinal))
            throw new InvalidDataException("AstrBot Agent 地址必须是本机 HTTP 地址。");
        if (string.IsNullOrWhiteSpace(apiKey) || string.IsNullOrWhiteSpace(keyId))
            throw new InvalidDataException("AstrBot Agent 密钥尚未配置。");
        using var request = new HttpRequestMessage(HttpMethod.Post, new Uri(root, "api/v1/chat"));
        request.Headers.Authorization = new AuthenticationHeaderValue("Bearer", apiKey);
        var body = new
        {
            username = "api_key:" + keyId,
            session_id = sessionId,
            config_id = configId,
            message,
            flags = new { enable_streaming = false, enable_reasoning = false, enable_inline_genui = false }
        };
        request.Content = new StringContent(JsonSerializer.Serialize(body), Encoding.UTF8, "application/json");
        using var response = await client.SendAsync(request, cancellationToken);
        var text = await response.Content.ReadAsStringAsync(cancellationToken);
        if (text.Length > 256 * 1024) throw new InvalidDataException("AstrBot 返回内容过大。");
        if (!response.IsSuccessStatusCode) return new(false, "", "AstrBot HTTP " + (int)response.StatusCode);
        try
        {
            using var doc = JsonDocument.Parse(text);
            var content = doc.RootElement.GetProperty("content").GetString() ?? "";
            return new(true, content);
        }
        catch (JsonException) { return new(false, "", "AstrBot 返回格式无效。"); }
    }
}