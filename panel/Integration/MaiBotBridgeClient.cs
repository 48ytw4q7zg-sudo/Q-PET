using System.Net.Http.Headers;
using System.Text;
using System.Text.Json;
using System.Text.Json.Nodes;

namespace QPet.Integration;

internal sealed record CooperationDispatch(bool Accepted, string Status, string? Error = null);

internal sealed class MaiBotBridgeClient(HttpClient client)
{
    internal async Task<CooperationDispatch> DeliverAsync(string baseUrl, string token, JsonObject envelope, CancellationToken cancellationToken)
    {
        var root = CooperationOptions.LoopbackRoot(baseUrl, "MaiBot 桥接");
        using var timeout = CancellationTokenSource.CreateLinkedTokenSource(cancellationToken);
        timeout.CancelAfter(TimeSpan.FromSeconds(30));
        using var request = new HttpRequestMessage(HttpMethod.Post, new Uri(root, "bridge/v1/events"));
        request.Headers.Authorization = new AuthenticationHeaderValue("Bearer", token);
        request.Content = new StringContent(envelope.ToJsonString(), Encoding.UTF8, "application/json");
        try
        {
            using var response = await client.SendAsync(request, HttpCompletionOption.ResponseHeadersRead, timeout.Token);
            if (!response.IsSuccessStatusCode) return new(false, "rejected", "MaiBot 桥接 HTTP " + (int)response.StatusCode);
            if (response.Content.Headers.ContentLength > 16384) throw new InvalidDataException("MaiBot 桥接响应过大。");
            await using var stream = await response.Content.ReadAsStreamAsync(timeout.Token);
            using var buffer = new MemoryStream();
            var bytes = new byte[4096];
            int read;
            while ((read = await stream.ReadAsync(bytes, timeout.Token)) > 0)
            {
                if (buffer.Length + read > 16384) throw new InvalidDataException("MaiBot 桥接响应过大。");
                buffer.Write(bytes, 0, read);
            }
            using var body = JsonDocument.Parse(buffer.ToArray());
            var accepted = body.RootElement.TryGetProperty("accepted", out var a) && a.ValueKind == JsonValueKind.True;
            return accepted ? new(true, "accepted") : new(false, "rejected", "MaiBot MessageGateway 未接纳消息，请检查网关与会话权限。");
        }
        catch (OperationCanceledException) { return new(false, "uncertain", "MaiBot 接纳回执超时；不自动重投此消息。"); }
        catch (Exception e) when (e is HttpRequestException or IOException or JsonException)
        { return new(false, "unavailable", "MaiBot 桥接不可用（" + e.GetType().Name + "）。"); }
    }
}
