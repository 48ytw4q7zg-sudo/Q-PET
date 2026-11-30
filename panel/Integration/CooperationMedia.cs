using System.Net;
using System.Net.Sockets;
using System.Security.Cryptography;
using System.Text.Json.Nodes;

namespace QPet.Integration;

internal sealed record PetAttachment(string Id, string Type, string Name, string ContentType, long Size)
{
    public string Url => "/api/cooperation/media/" + Id;
}

// Binary media crosses the bridge as bounded bytes, never as a caller-selected
// local path. Public downloads resolve and connect to the same validated IP.
internal static class CooperationMedia
{
    internal const int MaxBytes = 4 * 1024 * 1024;
    internal const int MaxTotalBytes = 5 * 1024 * 1024;
    internal static bool IsPublicAddress(IPAddress address)
    {
        if (address.IsIPv4MappedToIPv6) address = address.MapToIPv4();
        var b = address.GetAddressBytes();
        if (b.Length == 16)
            return (b[0] & 0xe0) == 0x20 && !(b[0] == 0x20 && b[1] == 0x01 &&
                (b[2] == 0 || b[2] == 0x0d && b[3] == 0xb8));
        return b[0] is not (0 or 10 or 127) && b[0] < 224 &&
            !(b[0] == 100 && b[1] is >= 64 and <= 127) &&
            !(b[0] == 169 && b[1] == 254) && !(b[0] == 172 && b[1] is >= 16 and <= 31) &&
            !(b[0] == 192 && (b[1] == 168 || b[1] == 0 || b[1] == 88 && b[2] == 99)) &&
            !(b[0] == 198 && (b[1] is 18 or 19 || b[1] == 51 && b[2] == 100)) &&
            !(b[0] == 203 && b[1] == 0 && b[2] == 113);
    }
    internal static Uri PublicUri(string value)
    {
        if (value.Length > 8192 || !Uri.TryCreate(value, UriKind.Absolute, out var uri) ||
            uri.Scheme is not ("http" or "https") || uri.UserInfo.Length != 0 || uri.IsLoopback ||
            uri.HostNameType is not (UriHostNameType.Dns or UriHostNameType.IPv4 or UriHostNameType.IPv6) ||
            uri.IdnHost.EndsWith(".local", StringComparison.OrdinalIgnoreCase) ||
            IPAddress.TryParse(uri.Host.Trim('[', ']'), out var address) && !IsPublicAddress(address))
            throw new InvalidDataException("媒体地址必须是公开 HTTP(S) 地址，不能读取本机或内网文件。");
        return uri;
    }
    internal static async Task<byte[]> ReadAsync(string payload, CancellationToken ct)
    {
        if (payload.StartsWith("base64://", StringComparison.Ordinal))
        {
            if (payload.Length > ((MaxBytes + 2) / 3) * 4 + 9) throw new InvalidDataException("媒体超过 4 MiB 限制。");
            byte[] bytes;
            try { bytes = Convert.FromBase64String(payload[9..]); }
            catch (FormatException) { throw new InvalidDataException("媒体 Base64 格式无效。"); }
            if (bytes.Length is < 1 or > MaxBytes) throw new InvalidDataException("媒体为空或超过 4 MiB 限制。");
            return bytes;
        }
        var uri = PublicUri(payload);
        using var timeout = CancellationTokenSource.CreateLinkedTokenSource(ct);
        timeout.CancelAfter(TimeSpan.FromSeconds(25));
        using var handler = new SocketsHttpHandler
        {
            UseProxy = false, AllowAutoRedirect = false, AutomaticDecompression = DecompressionMethods.None,
            ConnectCallback = async (context, token) =>
            {
                var addresses = await Dns.GetHostAddressesAsync(context.DnsEndPoint.Host, token);
                if (addresses.Length == 0 || addresses.Any(a => !IsPublicAddress(a)))
                    throw new InvalidDataException("媒体域名解析到本机或非公开地址。");
                foreach (var address in addresses)
                {
                    var socket = new Socket(address.AddressFamily, SocketType.Stream, ProtocolType.Tcp);
                    try { await socket.ConnectAsync(new IPEndPoint(address, context.DnsEndPoint.Port), token); return new NetworkStream(socket, ownsSocket: true); }
                    catch (SocketException) { socket.Dispose(); }
                    catch { socket.Dispose(); throw; }
                }
                throw new HttpRequestException("无法连接媒体服务器。");
            }
        };
        using var http = new HttpClient(handler) { Timeout = Timeout.InfiniteTimeSpan };
        for (var redirects = 0; redirects <= 3; redirects++)
        {
            using var response = await http.GetAsync(uri, HttpCompletionOption.ResponseHeadersRead, timeout.Token);
            if ((int)response.StatusCode is >= 300 and < 400 && response.Headers.Location is { } next)
            { uri = PublicUri(new Uri(uri, next).AbsoluteUri); continue; }
            if (!response.IsSuccessStatusCode) throw new InvalidDataException("媒体下载失败，HTTP " + (int)response.StatusCode + "。");
            return await ReadBoundedAsync(response.Content, MaxBytes, timeout.Token);
        }
        throw new InvalidDataException("媒体重定向次数过多。");
    }
    internal static async Task<byte[]> ReadBoundedAsync(HttpContent content, int limit, CancellationToken ct)
    {
        if (content.Headers.ContentLength > limit) throw new InvalidDataException("媒体或接口响应超过大小限制。");
        await using var stream = await content.ReadAsStreamAsync(ct);
        using var output = new MemoryStream();
        var buffer = new byte[16384];
        int n;
        while ((n = await stream.ReadAsync(buffer, ct)) != 0)
        {
            if (output.Length + n > limit) throw new InvalidDataException("媒体或接口响应超过大小限制。");
            output.Write(buffer, 0, n);
        }
        return output.ToArray();
    }
    internal static string Name(string? name, string type)
    {
        var value = (name ?? "").Replace('\\', '/').Split('/').Last();
        value = string.Concat(value.Where(c => !char.IsControl(c) && c is not ('<' or '>' or ':' or '"' or '|' or '?' or '*'))).Trim(' ', '.');
        return value.Length is > 0 and <= 120 ? value : type + "-attachment.bin";
    }
    internal static string Mime(byte[] bytes, string type)
    {
        if (bytes.Length >= 8 && bytes.AsSpan(0, 8).SequenceEqual(new byte[] {137,80,78,71,13,10,26,10})) return "image/png";
        if (bytes.Length > 3 && bytes[0] == 0xff && bytes[1] == 0xd8 && bytes[2] == 0xff) return "image/jpeg";
        if (bytes.Length > 6 && System.Text.Encoding.ASCII.GetString(bytes, 0, 6) is "GIF87a" or "GIF89a") return "image/gif";
        if (bytes.Length > 12 && System.Text.Encoding.ASCII.GetString(bytes, 0, 4) == "RIFF")
        {
            var kind = System.Text.Encoding.ASCII.GetString(bytes, 8, 4);
            if (kind == "WEBP") return "image/webp";
            if (kind == "WAVE") return "audio/wav";
        }
        if (bytes.Length > 4 && System.Text.Encoding.ASCII.GetString(bytes, 0, 4) == "OggS") return "audio/ogg";
        if (bytes.Length > 4 && System.Text.Encoding.ASCII.GetString(bytes, 0, 4) == "fLaC") return "audio/flac";
        if (bytes.Length > 5 && System.Text.Encoding.ASCII.GetString(bytes, 0, 5) == "#!AMR") return "audio/amr";
        if (bytes.Length > 10 && (System.Text.Encoding.ASCII.GetString(bytes, 0, 9) == "#!SILK_V3" ||
            bytes[0] == 2 && System.Text.Encoding.ASCII.GetString(bytes, 1, 9) == "#!SILK_V3")) return "audio/silk";
        if (bytes.Length > 3 && (System.Text.Encoding.ASCII.GetString(bytes, 0, 3) == "ID3" || bytes[0] == 0xff && (bytes[1] & 0xe0) == 0xe0)) return "audio/mpeg";
        if (bytes.Length > 12 && System.Text.Encoding.ASCII.GetString(bytes, 4, 4) == "ftyp") return type == "record" ? "audio/mp4" : "video/mp4";
        return "application/octet-stream";
    }
    internal static async Task<JsonArray> NormalizeAsync(JsonArray segments, CancellationToken ct)
    {
        if (segments.Count is < 1 or > 64 || segments.ToJsonString().Length > 8 * 1024 * 1024) throw new InvalidDataException("协作消息过大。");
        var result = new JsonArray();
        var total = 0;
        foreach (var item in segments)
        {
            var type = item?["type"]?.GetValue<string>() ?? "";
            if (type is not ("image" or "record" or "video" or "file")) { result.Add(item?.DeepClone()); continue; }
            var data = item?["data"] as JsonObject ?? throw new InvalidDataException("无效媒体段。");
            var payload = data["file"]?.GetValue<string>() ?? "";
            var bytes = await ReadAsync(payload, ct);
            total += bytes.Length;
            if (total > MaxTotalBytes) throw new InvalidDataException("单次附件合计超过 5 MiB。");
            var normalized = new JsonObject { ["file"] = "base64://" + Convert.ToBase64String(bytes) };
            if (type == "file") normalized["name"] = Name(data["name"]?.GetValue<string>(), type);
            result.Add(new JsonObject { ["type"] = type, ["data"] = normalized });
        }
        return result;
    }
}

internal sealed class CooperationMediaStore(string root)
{
    internal async Task<PetAttachment[]> SaveAsync(JsonArray segments, CancellationToken ct)
    {
        Directory.CreateDirectory(root);
        var attachments = new List<PetAttachment>();
        foreach (var segment in segments)
        {
            var type = segment?["type"]?.GetValue<string>() ?? "";
            if (type is not ("image" or "record" or "video" or "file")) continue;
            var bytes = await CooperationMedia.ReadAsync(segment?["data"]?["file"]?.GetValue<string>() ?? "", ct);
            var id = Convert.ToHexString(SHA256.HashData(bytes)).ToLowerInvariant();
            var meta = new PetAttachment(id, type, CooperationMedia.Name(segment?["data"]?["name"]?.GetValue<string>(), type), CooperationMedia.Mime(bytes, type), bytes.Length);
            await File.WriteAllBytesAsync(Path.Combine(root, id), bytes, ct);
            await File.WriteAllTextAsync(Path.Combine(root, id + ".json"), System.Text.Json.JsonSerializer.Serialize(meta), ct);
            attachments.Add(meta);
        }
        // Bounded private history; never remove an attachment in the current bubble.
        foreach (var old in new DirectoryInfo(root).EnumerateFiles("*.json").OrderByDescending(f => f.LastWriteTimeUtc).Skip(128))
        {
            var id = Path.GetFileNameWithoutExtension(old.Name);
            if (attachments.Any(a => a.Id == id)) continue;
            File.Delete(Path.Combine(root, id)); old.Delete();
        }
        return attachments.ToArray();
    }
    internal (string Path, PetAttachment Meta)? Find(string id)
    {
        if (id.Length != 64 || id.Any(c => !char.IsAsciiHexDigit(c))) return null;
        var path = Path.Combine(root, id);
        if (!File.Exists(path) || !File.Exists(path + ".json")) return null;
        var meta = System.Text.Json.JsonSerializer.Deserialize<PetAttachment>(File.ReadAllText(path + ".json"));
        return meta is null ? null : (path, meta);
    }
}
