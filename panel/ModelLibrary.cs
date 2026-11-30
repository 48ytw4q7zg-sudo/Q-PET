using System.Security.Cryptography;
using System.Text.Json;
using System.Text.Json.Serialization;
using QPet.Core;

namespace QPet;

internal sealed class ModelLibrary(string dataDirectory, string applicationDirectory)
{
    private static readonly JsonSerializerOptions Json = new() { PropertyNameCaseInsensitive = true };
    private sealed record Selection(string? Core = null, string? Hash = null, string? Model = null)
    {
        [JsonPropertyName("schemaVersion")] public int SchemaVersion { get; init; } = PersonalDataSchema.Current;
        [JsonExtensionData] public Dictionary<string, JsonElement>? ExtensionData { get; init; }
    }
    private readonly string config = Path.Combine(dataDirectory, "runtime.json");
    internal CubismPackage? Package { get; private set; }
    internal string? Notice { get; private set; }
    internal string Revision { get; private set; } = "sprite";
    internal bool BuiltIn { get; private set; }
    private DateTime lastRead = DateTime.MinValue;
    private string? coreHash;
    internal bool VerifyCore(Stream stream) { var hash = Convert.ToHexString(SHA256.HashData(stream)); stream.Position = 0; return hash == coreHash; }

    private Selection ReadSelection() => File.Exists(config) ? PersonalDataSchema.Read<Selection>(config, Json) : new();
    private static string Hash(string path) { using var f = File.OpenRead(path); return Convert.ToHexString(SHA256.HashData(f)); }

    internal void Select(string kind, string path)
    {
        var selected = ReadSelection();
        var full = Path.GetFullPath(path);
        if (full.StartsWith(@"\\", StringComparison.Ordinal) || !File.Exists(full)) throw new ArgumentException("请选择本机普通文件。");
        if (kind == "--use-core")
        {
            if (!string.Equals(Path.GetFileName(full), "live2dcubismcore.min.js", StringComparison.OrdinalIgnoreCase)) throw new ArgumentException("需要官方 Web SDK 中的 live2dcubismcore.min.js。");
            using (var core = new CubismResource(full, "text/javascript", 8 * 1024 * 1024).Open()) { }
            selected = selected with { Core = full, Hash = Hash(full) };
        }
        else selected = selected with { Model = full };
        if (selected.Core is null) throw new InvalidDataException("请先配置获得授权的官方 Cubism Core。");
        var model = selected.Model ?? Path.Combine(applicationDirectory, "model", "q-pet.model3.json");
        _ = CubismPackage.Load(selected.Core, model);
        Directory.CreateDirectory(dataDirectory);
        string temp = Path.Combine(dataDirectory, $"runtime-{Guid.NewGuid():N}.tmp");
        try
        {
            PersonalDataSchema.RequireWritable(config);
            File.WriteAllBytes(temp, JsonSerializer.SerializeToUtf8Bytes(selected, Json));
            File.Move(temp, config, true);
        }
        finally { File.Delete(temp); }
    }

    internal void Refresh()
    {
        var stamp = File.GetLastWriteTimeUtc(config);
        if (stamp == lastRead) return;
        lastRead = stamp; Package = null; coreHash = null; Revision = "sprite";
        try
        {
            var s = ReadSelection();
            if (s.Core is null) { Notice = "本机尚未配置获授权的 Cubism Core。"; return; }
            if (Hash(s.Core) != s.Hash) throw new InvalidDataException("本机 Cubism Core 已变化，请重新选择官方文件。");
            var bundled = Path.Combine(applicationDirectory, "model", "q-pet.model3.json");
            BuiltIn = s.Model is null || string.Equals(s.Model, bundled, StringComparison.OrdinalIgnoreCase);
            coreHash = s.Hash; Package = CubismPackage.Load(s.Core, s.Model ?? bundled);
            Revision = stamp.Ticks.ToString(); Notice = null;
        }
        catch (Exception ex) when (ex is IOException or InvalidDataException or JsonException or UnauthorizedAccessException or ArgumentException)
        { Notice = "Cubism 资源无法载入，请核对本机 Core 和模型。"; }
    }
}
