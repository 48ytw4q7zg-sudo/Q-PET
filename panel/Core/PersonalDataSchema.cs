using System.Text.Json;

namespace QPet.Core;

// A missing marker is the existing legacy shape. Unknown fields within version
// 1 are opaque data; an unknown version is never permission to rewrite a file.
internal static class PersonalDataSchema
{
    internal const int Current = 1;
    private const int DefaultLimit = 8 * 1024 * 1024;

    internal static bool IsLegacyFile(string path, int limit)
    {
        using var document = Open(path, limit);
        Validate(document.RootElement);
        return !document.RootElement.EnumerateObject()
            .Any(property => property.Name.Equals("schemaVersion", StringComparison.OrdinalIgnoreCase));
    }

    internal static void Validate(JsonElement value)
    {
        if (value.ValueKind != JsonValueKind.Object)
            throw new InvalidDataException("个人数据必须是 JSON 对象。");
        var found = false;
        foreach (var property in value.EnumerateObject())
        {
            if (!property.Name.Equals("schemaVersion", StringComparison.OrdinalIgnoreCase)) continue;
            if (found || property.Value.ValueKind != JsonValueKind.Number ||
                !property.Value.TryGetInt32(out var version) || version != Current)
                throw new InvalidDataException("个人数据版本不受支持，请保留原文件并使用兼容版本。");
            found = true;
        }
    }

    private static JsonDocument Open(string path, int limit)
    {
        using var input = new FileStream(path, FileMode.Open, FileAccess.Read, FileShare.Read);
        if (input.Length > limit) throw new InvalidDataException("个人数据文件超出大小限制。");
        return JsonDocument.Parse(input);
    }

    internal static T Read<T>(string path, JsonSerializerOptions options, int limit = DefaultLimit)
    {
        using var document = Open(path, limit);
        Validate(document.RootElement);
        return document.RootElement.Deserialize<T>(options) ?? throw new InvalidDataException("个人数据内容为空。");
    }

    internal static void RequireWritable(string path, int limit = DefaultLimit)
    {
        if (!File.Exists(path)) return;
        using var document = Open(path, limit);
        Validate(document.RootElement);
    }
}
