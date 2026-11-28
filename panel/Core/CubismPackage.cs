using System.Text.Json;

namespace QPet.Core;

public sealed record CubismResource(string Path, string ContentType, long Limit)
{
    public FileStream Open()
    {
        for (string? entry = Path; !string.IsNullOrEmpty(entry); entry = System.IO.Path.GetDirectoryName(entry))
            if ((File.GetAttributes(entry) & FileAttributes.ReparsePoint) != 0)
                throw new InvalidDataException("模型资源必须是本地普通文件。");
        var stream = File.OpenRead(Path);
        if (stream.Length is > 0 && stream.Length <= Limit)
            return stream;
        stream.Dispose();
        throw new InvalidDataException("模型文件大小超出限制。");
    }
}

public sealed class CubismPackage
{
    private const long JsonLimit = 8 * 1024 * 1024;
    private const long TextureLimit = 64 * 1024 * 1024;
    public const string ModelRoute = "/live/q-pet.model3.json";
    public const string CoreRoute = "/vendor/live2dcubismcore.min.js";
    public IReadOnlyDictionary<string, CubismResource> Resources { get; }

    private CubismPackage(Dictionary<string, CubismResource> resources) => Resources = resources;

    public static CubismPackage Load(string core, string model)
    {
        core = Path.GetFullPath(core);
        model = Path.GetFullPath(model);
        if (!Path.GetFileName(core).Equals("live2dcubismcore.min.js", StringComparison.OrdinalIgnoreCase) ||
            !model.EndsWith(".model3.json", StringComparison.OrdinalIgnoreCase))
            throw new InvalidDataException("请选择官方 live2dcubismcore.min.js 与 .model3.json。");
        string directory = Path.GetDirectoryName(model)!;
        var resources = new Dictionary<string, CubismResource>(StringComparer.Ordinal);
        resources.Add(CoreRoute, ValidateAbsolute(core, "text/javascript", JsonLimit));
        var jsonFile = ValidateAbsolute(model, "application/json", JsonLimit);
        resources.Add(ModelRoute, jsonFile);
        using var jsonStream = jsonFile.Open();
        using var document = JsonDocument.Parse(jsonStream);
        var root = document.RootElement;
        if (root.ValueKind != JsonValueKind.Object || !root.TryGetProperty("Version", out var version) ||
            version.ValueKind != JsonValueKind.Number || !version.TryGetInt32(out int schema) || schema != 3 ||
            !root.TryGetProperty("FileReferences", out var refs) || refs.ValueKind != JsonValueKind.Object)
            throw new InvalidDataException("模型必须使用 Cubism model3 格式。");

        var moc = Add(RequiredString(refs, "Moc"), "application/octet-stream", TextureLimit, ".moc3");
        using (var file = moc.Open())
        {
            Span<byte> signature = stackalloc byte[4];
            if (file.ReadAtLeast(signature, signature.Length, false) != 4 || !signature.SequenceEqual("MOC3"u8))
                throw new InvalidDataException("模型网格缺少 MOC3 文件签名。");
        }
        if (!refs.TryGetProperty("Textures", out var textures) || textures.ValueKind != JsonValueKind.Array ||
            textures.GetArrayLength() is < 1 or > 16)
            throw new InvalidDataException("模型必须包含 1 至 16 张纹理。");
        foreach (var texture in textures.EnumerateArray())
        {
            var file = ValueString(texture);
            string type = Path.GetExtension(file).ToLowerInvariant() switch
            {
                ".png" => "image/png",
                ".webp" => "image/webp",
                ".jpg" or ".jpeg" => "image/jpeg",
                _ => throw new InvalidDataException("模型纹理须为 PNG、WebP 或 JPEG。"),
            };
            Add(file, type, TextureLimit, Path.GetExtension(file));
        }
        foreach (var (key, suffix) in new[] { ("Physics", ".physics3.json"), ("Pose", ".pose3.json"),
            ("UserData", ".userdata3.json"), ("DisplayInfo", ".cdi3.json") })
        {
            if (refs.TryGetProperty(key, out var entry))
                Add(ValueString(entry), "application/json", JsonLimit, suffix);
        }
        if (refs.TryGetProperty("Expressions", out var expressions))
            AddFiles(expressions, ".exp3.json");
        if (refs.TryGetProperty("Motions", out var motions))
        {
            if (motions.ValueKind != JsonValueKind.Object)
                throw new InvalidDataException("模型动作组格式无效。");
            foreach (var group in motions.EnumerateObject())
                AddFiles(group.Value, ".motion3.json");
        }
        return new(resources);

        void AddFiles(JsonElement collection, string extension)
        {
            if (collection.ValueKind != JsonValueKind.Array || collection.GetArrayLength() > 128)
                throw new InvalidDataException("模型表情或动作列表无效。");
            foreach (var entry in collection.EnumerateArray())
                Add(RequiredString(entry, "File"), "application/json", JsonLimit, extension);
        }

        CubismResource Add(string relative, string type, long limit, string suffix)
        {
            if (relative.Length > 300 || !relative.EndsWith(suffix, StringComparison.OrdinalIgnoreCase) ||
                relative.IndexOfAny(['\\', ':', '?', '#', '%', '\0']) >= 0 ||
                relative.Split('/').Any(segment => segment is "" or "." or ".." ||
                    segment.EndsWith(' ') || segment.EndsWith('.') ||
                    segment.IndexOfAny(Path.GetInvalidFileNameChars()) >= 0))
                throw new InvalidDataException("模型引用须为模型目录中的相对文件。");
            if (resources.Count >= 192)
                throw new InvalidDataException("模型资源数量超过 192 个。");
            string route = "/live/" + relative;
            string candidate = directory;
            foreach (var segment in relative.Split('/'))
            {
                candidate = Path.Combine(candidate, segment);
                if ((File.GetAttributes(candidate) & FileAttributes.ReparsePoint) != 0)
                    throw new InvalidDataException("模型资源目录内不支持符号链接。");
            }
            var value = ValidateAbsolute(candidate, type, limit);
            if (resources.TryGetValue(route, out var existing) && existing != value)
                throw new InvalidDataException("模型资源引用冲突。");
            resources[route] = value;
            return value;
        }
    }

    private static CubismResource ValidateAbsolute(string path, string type, long limit)
    {
        if (path.StartsWith(@"\\", StringComparison.Ordinal))
            throw new InvalidDataException("请选择本机磁盘上的模型文件。");
        var resource = new CubismResource(path, type, limit);
        using var stream = resource.Open();
        return resource;
    }

    private static string RequiredString(JsonElement json, string key) =>
        json.ValueKind == JsonValueKind.Object && json.TryGetProperty(key, out var entry) ? ValueString(entry) :
        throw new InvalidDataException("模型缺少必需的文件引用。");

    private static string ValueString(JsonElement element) =>
        element.ValueKind == JsonValueKind.String && element.GetString() is { Length: > 0 } value ? value :
        throw new InvalidDataException("模型文件引用必须为非空字符串。");
}
