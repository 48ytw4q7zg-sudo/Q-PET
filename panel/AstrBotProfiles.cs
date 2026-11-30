using System.Net.Http.Headers;
using System.Text.Json;
using System.Text.RegularExpressions;

namespace QPet;

// The chat-scoped profile API returns names/ids, never complete native settings.
internal static class AstrBotProfiles
{
    internal sealed record Profile(string Id, string Name);

    internal static async Task<Profile[]> ReadAsync(Uri origin, string key, CancellationToken ct)
    {
        if (origin.Scheme != "http" || origin.Host != "127.0.0.1" || origin.AbsolutePath != "/" ||
            origin.UserInfo.Length != 0 || origin.Query.Length != 0 || origin.Fragment.Length != 0 ||
            key.Length is < 1 or > 2048 || key.Any(c => c < 33 || c > 126))
            throw new SuiteOperationException("AstrBot 内部连接设置无效，请重新保存统一设置。");
        using var timeout = CancellationTokenSource.CreateLinkedTokenSource(ct);
        timeout.CancelAfter(TimeSpan.FromSeconds(15));
        using var client = new HttpClient(new SocketsHttpHandler
        { UseProxy = false, UseCookies = false, AllowAutoRedirect = false, ConnectTimeout = TimeSpan.FromSeconds(5) })
        { Timeout = Timeout.InfiniteTimeSpan };
        using var request = new HttpRequestMessage(HttpMethod.Get, new Uri(origin, "api/v1/chat/configs"));
        request.Headers.Authorization = new AuthenticationHeaderValue("Bearer", key);
        try
        {
            using var response = await client.SendAsync(request, HttpCompletionOption.ResponseHeadersRead, timeout.Token);
            if (!response.IsSuccessStatusCode)
                throw new SuiteOperationException((int)response.StatusCode switch
                {
                    401 or 403 => "AstrBot 配置列表鉴权失败，内部 API Key 需要 chat 权限；请重新保存统一设置。",
                    >= 300 and < 400 => "AstrBot 配置接口发生跳转，已拒绝携带凭据跟随跳转。",
                    _ => "AstrBot 尚未提供配置列表，请先启动组件并等待初始化完成。"
                });
            await using var stream = await response.Content.ReadAsStreamAsync(timeout.Token);
            var bytes = new byte[256 * 1024 + 1];
            var size = await stream.ReadAtLeastAsync(bytes, bytes.Length, false, timeout.Token);
            if (size == bytes.Length) throw new SuiteOperationException("AstrBot 配置列表过大，无法读取。");
            using var parsed = JsonDocument.Parse(bytes.AsMemory(0, size));
            var value = parsed.RootElement;
            if (value.ValueKind != JsonValueKind.Object || !value.TryGetProperty("status", out var status) || status.GetString() != "ok" ||
                !value.TryGetProperty("data", out var data) || data.ValueKind != JsonValueKind.Object ||
                !data.TryGetProperty("info_list", out var list) || list.ValueKind != JsonValueKind.Array)
                throw new SuiteOperationException("AstrBot 未返回受支持的配置列表。");
            var profiles = new List<Profile>();
            foreach (var row in list.EnumerateArray().Take(500))
            {
                if (row.ValueKind != JsonValueKind.Object || !row.TryGetProperty("id", out var idValue) || idValue.ValueKind != JsonValueKind.String) continue;
                var id = idValue.GetString()!;
                if (!Regex.IsMatch(id, "^[A-Za-z0-9_-]{1,120}$") || id.Contains(key, StringComparison.Ordinal)) continue;
                var name = row.TryGetProperty("name", out var nameValue) && nameValue.ValueKind == JsonValueKind.String ? nameValue.GetString()! : id;
                if (name.Contains(key, StringComparison.Ordinal)) name = id;
                name = new string(name.Where(c => !char.IsControl(c)).Take(160).ToArray());
                profiles.Add(new(id, name.Length == 0 ? id : name));
            }
            return profiles.DistinctBy(p => p.Id).ToArray();
        }
        catch (OperationCanceledException) when (!ct.IsCancellationRequested)
        { throw new SuiteOperationException("读取 AstrBot 配置列表超时，请确认组件已启动。"); }
        catch (HttpRequestException) { throw new SuiteOperationException("无法连接 AstrBot，请先启动 AstrBot 组件。"); }
        catch (Exception e) when (e is JsonException or InvalidOperationException)
        { throw new SuiteOperationException("AstrBot 配置列表格式无效。"); }
    }
}
