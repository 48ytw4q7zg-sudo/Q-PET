using System.Net.Http.Headers;
using System.Text;
using System.Text.Json;

namespace QPet.Integration;

// Posts Q-PET-normalized events into the MaiBot MessageGateway bridge plugin.
internal sealed class MaiBotBridgeClient(HttpClient client)
{
    internal async Task<bool> DeliverAsync(string baseUrl, string token, JsonObjectEnvelope envelope,
        CancellationToken cancellationToken)
    {
        if (!Uri.TryCreate(baseUrl, UriKind.Absolute, out var root) || root.Scheme != Uri.UriSchemeHttp ||
            !root.Host.Equals("127.0.0.1", StringComparison.Ordinal))
            throw new InvalidDataException("MaiBot 桥接地址必须是本机 HTTP 地址。");
        using var request = new HttpRequestMessage(HttpMethod.Post, new Uri(root, "bridge/v1/events"));
        request.Headers.Authorization = new AuthenticationHeaderValue("Bearer", token);
        request.Content = new StringContent(envelope.ToJson(), Encoding.UTF8, "application/json");
        using var response = await client.SendAsync(request, cancellationToken);
        return response.IsSuccessStatusCode;
    }
}

internal sealed class JsonObjectEnvelope
{
    private readonly Dictionary<string, object?> values;
    internal JsonObjectEnvelope(Dictionary<string, object?> values) => this.values = values;
    internal string ToJson() => JsonSerializer.Serialize(values);
}