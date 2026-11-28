using System.Globalization;
using System.Net;
using System.Text.Json;

namespace QPet.Core;

public sealed record BillingSnapshot(string Currency, decimal? Balance, decimal? SpentToday,
    decimal? LastTurnCost, long? LastTurnTokens, DateTimeOffset? UpdatedAt)
{
    public string Mood(decimal lowThreshold) => Balance switch
    {
        null => "余额未提供",
        0 => "余额为零",
        var amount when amount <= lowThreshold => "余额偏低",
        _ => "余额充足",
    };
}

public sealed class BillingClient : IDisposable
{
    private const int PayloadLimit = 16 * 1024;
    private readonly HttpClient client = new(new SocketsHttpHandler
    {
        AllowAutoRedirect = false,
        UseProxy = false,
        UseCookies = false,
        AutomaticDecompression = DecompressionMethods.None,
        ConnectTimeout = TimeSpan.FromSeconds(2),
        PooledConnectionLifetime = TimeSpan.FromMinutes(2),
    })
    { Timeout = Timeout.InfiniteTimeSpan };

    public static bool TryGetEndpoint(string? input, out Uri endpoint)
    {
        endpoint = null!;
        if (!Uri.TryCreate(input, UriKind.Absolute, out var uri) ||
            uri.Scheme is not ("http" or "https") || uri.UserInfo.Length != 0 ||
            uri.Query.Length != 0 || uri.Fragment.Length != 0 || uri.Port < 1 ||
            uri.IdnHost is not ("127.0.0.1" or "::1" or "[::1]"))
            return false;
        endpoint = uri;
        return true;
    }

    public async Task<BillingSnapshot> FetchAsync(string input, CancellationToken cancellationToken)
    {
        if (!TryGetEndpoint(input, out var endpoint))
            throw new ArgumentException("只支持 127.0.0.1 或 [::1] 的本机代理。", nameof(input));
        using var timeout = CancellationTokenSource.CreateLinkedTokenSource(cancellationToken);
        timeout.CancelAfter(TimeSpan.FromSeconds(3));
        using var request = new HttpRequestMessage(HttpMethod.Get, endpoint);
        request.Headers.Accept.ParseAdd("application/json");
        using var response = await client.SendAsync(request, HttpCompletionOption.ResponseHeadersRead, timeout.Token);
        response.EnsureSuccessStatusCode();
        if (response.Content.Headers.ContentLength > PayloadLimit ||
            response.Content.Headers.ContentType?.MediaType != "application/json")
            throw new InvalidDataException("代理须返回不超过 16 KiB 的 application/json。");

        await using var stream = await response.Content.ReadAsStreamAsync(timeout.Token);
        var bytes = new byte[PayloadLimit + 1];
        var read = await stream.ReadAtLeastAsync(bytes, bytes.Length, false, timeout.Token);
        if (read > PayloadLimit)
            throw new InvalidDataException("代理响应超过 16 KiB。");
        using var document = JsonDocument.Parse(bytes.AsMemory(0, read));
        return Parse(document.RootElement);
    }

    internal static BillingSnapshot Parse(JsonElement root)
    {
        if (root.ValueKind != JsonValueKind.Object)
            throw new InvalidDataException("代理响应须为 JSON 对象。");
        string currency;
        decimal? balance;
        if (root.TryGetProperty("balances", out var accounts))
            (currency, balance) = DshBalance(root, accounts);
        else
        {
            currency = Currency(root) ?? throw new InvalidDataException("代理须提供三位大写货币代码，例如 CNY。");
            balance = Money(root, "balance", -1_000_000_000m);
        }
        var spent = Money(root, "spentToday", 0);
        var cost = Money(root, "lastTurnCost", 0);
        long? tokens = null;
        if (root.TryGetProperty("lastTurnTokens", out var count) && count.ValueKind != JsonValueKind.Null)
        {
            if (count.ValueKind != JsonValueKind.Number || !count.TryGetInt64(out long amount) || amount < 0)
                throw new InvalidDataException("代理的单轮 token 须为非负整数。");
            tokens = amount;
        }
        if (balance is null && spent is null && cost is null && tokens is null)
            throw new InvalidDataException("代理未提供余额或用量。");
        DateTimeOffset? updatedAt = null;
        if (root.TryGetProperty("updatedAt", out var updated) && updated.ValueKind != JsonValueKind.Null)
        {
            if (updated.ValueKind != JsonValueKind.String || !updated.TryGetDateTimeOffset(out var timestamp))
                throw new InvalidDataException("代理的更新时间须为 ISO 8601。");
            updatedAt = timestamp;
        }
        return new(currency, balance, spent, cost, tokens, updatedAt);
    }

    // dsh-statusbar's local balance endpoint also accepts the vendor's decimal-string representation.
    private static (string Currency, decimal? Balance) DshBalance(JsonElement root, JsonElement accounts)
    {
        if (!root.TryGetProperty("ok", out var ok) || ok.ValueKind != JsonValueKind.True ||
            accounts.ValueKind != JsonValueKind.Array || accounts.GetArrayLength() is < 1 or > 32)
            throw new InvalidDataException("DSH 本机代理未返回可用账号余额。");
        (string Currency, decimal? Balance)? available = null;
        foreach (var account in accounts.EnumerateArray())
        {
            if (account.ValueKind != JsonValueKind.Object || Currency(account) is not { } currency ||
                !account.TryGetProperty("totalBalance", out var value))
                continue;
            decimal total = 0;
            bool parsed = value.ValueKind switch
            {
                JsonValueKind.Number => value.TryGetDecimal(out total),
                JsonValueKind.String => decimal.TryParse(value.GetString(),
                    NumberStyles.AllowLeadingSign | NumberStyles.AllowDecimalPoint, CultureInfo.InvariantCulture, out total),
                _ => false,
            };
            if (!parsed || total is < -1_000_000_000m or > 1_000_000_000m)
                continue;
            if (currency == "CNY")
                return (currency, total);
            available ??= (currency, total);
        }
        return available ?? throw new InvalidDataException("DSH 余额金额或货币无效。");
    }

    private static string? Currency(JsonElement root) =>
        root.TryGetProperty("currency", out var unit) && unit.ValueKind == JsonValueKind.String &&
        unit.GetString() is { Length: 3 } currency && currency.All(ch => ch is >= 'A' and <= 'Z') ? currency : null;

    private static decimal? Money(JsonElement root, string name, decimal min)
    {
        if (!root.TryGetProperty(name, out var value) || value.ValueKind == JsonValueKind.Null)
            return null;
        if (value.ValueKind != JsonValueKind.Number || !value.TryGetDecimal(out var amount) ||
            amount < min || amount > 1_000_000_000m)
            throw new InvalidDataException($"代理字段 {name} 的金额无效。");
        return amount;
    }

    public static string FormatMoney(decimal? value, string currency) =>
        value is { } amount ? $"{amount.ToString("0.00##", CultureInfo.CurrentCulture)} {currency}" : "—";

    public void Dispose() => client.Dispose();
}
