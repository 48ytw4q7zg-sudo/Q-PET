using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using System.Text.Json.Nodes;

namespace QPet.Social;

internal sealed partial class LocalModel
{
    // Remote providers are an explicit suite setting; legacy import paths keep
    // their loopback-only boundary. Never carry credentials in the URL itself.
    internal static bool SuiteUri(string? value, out Uri uri)
    {
        uri = null!;
        if (string.IsNullOrWhiteSpace(value) || value.Length > 2048 || value.Any(c => c <= ' ') || value.Contains('\\') ||
            !Uri.TryCreate(value, UriKind.Absolute, out var candidate) ||
            candidate.Scheme is not ("http" or "https") || candidate.UserInfo.Length > 0 ||
            candidate.Query.Length > 0 || candidate.Fragment.Length > 0 || candidate.Port <= 0 ||
            (candidate.Scheme != "https" && !LocalUri(value, out _))) return false;
        uri = candidate;
        return true;
    }

    internal static (string BaseUrl, string Model, int MaxTokens, string Key) SuiteModel(string file)
    {
        if (!Path.IsPathFullyQualified(file) || Path.GetFileName(file) != "suite.json")
            throw new InvalidDataException("一体化模型配置位置无效。");
        var config = CompanionSuite.ReadObject(file);
        var model = config["model"] as JsonObject ?? throw new InvalidDataException("一体化模型配置缺失。");
        var url = model["baseUrl"]?.GetValue<string>() ?? "";
        var id = model["id"]?.GetValue<string>() ?? "";
        var key = model["apiKey"]?.GetValue<string>() ?? "";
        var budget = model["maxTokens"]?.GetValue<int>() ?? 4096;
        if (!SuiteUri(url, out _) || !UsableId(id) || budget is < 256 or > 32768 ||
            key.Length > 4096 || key.IndexOfAny(['\r', '\n', '\0']) >= 0)
            throw new InvalidDataException("一体化模型地址、标识或预算无效。");
        if (key.Length == 0 && (model["allowEmptyApiKey"]?.GetValue<bool>() != true || !LocalUri(url, out _)))
            throw new InvalidDataException("请在一体化配置中填写模型 API Key。");
        return (url.TrimEnd('/'), id, budget, key);
    }

    private static string SuiteFingerprint(string url, string id) =>
        Convert.ToHexString(SHA256.HashData(Encoding.UTF8.GetBytes(url + "\n" + id)));

    internal ModelCatalog BindSuite(string configFile)
    {
        var value = SuiteModel(configFile);
        var provider = new Provider(value.BaseUrl, "openai-completions",
            new("qpet-suite", Path.GetFullPath(configFile), SuiteFingerprint(value.BaseUrl, value.Model)),
            value.Model, [new(value.Model, value.MaxTokens)]);
        lock (directoryLock)
        {
            Directory.CreateDirectory(root);
            var temporary = path + "." + Guid.NewGuid().ToString("N") + ".tmp";
            try
            {
                File.WriteAllBytes(temporary, JsonSerializer.SerializeToUtf8Bytes(provider, Json));
                File.Move(temporary, path, true);
            }
            finally { File.Delete(temporary); }
            var shelf = Shelf();
            if (shelf.Selected is not null) SaveShelf(shelf with { Selected = null });
            File.Delete(directoryFile);
            return CatalogFor(provider);
        }
    }

    private static Auth? SuiteAuth(Provider provider)
    {
        var value = SuiteModel(provider.CredentialRef.Id);
        if (value.BaseUrl != provider.BaseUrl ||
            SuiteFingerprint(value.BaseUrl, value.Model) != provider.CredentialRef.Fingerprint)
            throw new InvalidDataException("一体化模型配置已变化，请重新应用一体化配置。");
        return new(value.Key);
    }
}
