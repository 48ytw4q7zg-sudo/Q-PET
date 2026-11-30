using System.Diagnostics;
using System.Security.Cryptography;
using System.Text.Json.Nodes;
using System.Text.RegularExpressions;

namespace QPet;

// The existing suite pointer selects components and the panel/desktop together.
// User data stays at Home; the retained home launcher follows this selection.
internal static class ProgramGeneration
{
    internal sealed record Binding(string Root, string Home, string ProgramRoot, string Assembly,
        string Desktop, string Dotnet, string SourceCommit, bool Legacy)
    {
        internal string Electron => Path.Combine(Desktop, "node_modules", "electron", "dist", "electron.exe");
    }
    private const string Failure = "Q-PET 程序版本未通过安装归属或完整性校验，请保留当前数据并修复安装。";
    private static readonly Regex Commit = new("^[a-f0-9]{40}$", RegexOptions.CultureInvariant);
    private static readonly Regex Hash = new("^[a-f0-9]{64}$", RegexOptions.CultureInvariant);
    private static readonly string[] RequiredFiles = ["panel/QPet.Panel.dll", "panel/QPet.Panel.deps.json",
        "panel/QPet.Panel.runtimeconfig.json", "desktop/package.json", "desktop/main.cjs",
        "desktop/program-generation.cjs", "desktop/preload.cjs", "desktop/window-geometry.cjs",
        "desktop/runtime.json", "desktop/node_modules/electron/dist/electron.exe"];
    internal static bool Same(string left, string right) => string.Equals(Path.TrimEndingDirectorySeparator(Path.GetFullPath(left)),
        Path.TrimEndingDirectorySeparator(Path.GetFullPath(right)), OperatingSystem.IsWindows() ? StringComparison.OrdinalIgnoreCase : StringComparison.Ordinal);
    private static string Text(JsonNode? value) => value is JsonValue item && item.TryGetValue<string>(out var text) ? text : "";
    private static bool Version(JsonObject value) => value["schemaVersion"] is JsonValue item && item.TryGetValue<int>(out var version) && version == 1;
    private static string Absolute(JsonNode? value) => AppPaths.SafeDirectory(Text(value));
    private static string Digest(string path) { using var stream = File.OpenRead(path); return Convert.ToHexString(SHA256.HashData(stream)).ToLowerInvariant(); }

    private static void NoLinks(string path)
    {
        for (string? item = Path.GetFullPath(path); item is not null; item = Path.GetDirectoryName(item))
        {
            try { if ((File.GetAttributes(item) & FileAttributes.ReparsePoint) != 0) throw new InvalidDataException(Failure); }
            catch (FileNotFoundException) { }
            catch (DirectoryNotFoundException) { }
        }
    }
    private static JsonObject? Read(string file, int limit = 4 * 1024 * 1024)
    {
        NoLinks(file);
        if (!File.Exists(file)) return null;
        using var stream = new FileStream(file, FileMode.Open, FileAccess.Read, FileShare.ReadWrite | FileShare.Delete);
        if (stream.Length > limit) throw new InvalidDataException(Failure);
        return JsonNode.Parse(stream) as JsonObject ?? throw new InvalidDataException(Failure);
    }
    private static string Relative(string root, string name)
    {
        if (name.Length is < 1 or > 1024 || name.IndexOfAny(['\\', ':', '\0', '\r', '\n']) >= 0 ||
            name.Split('/').Any(part => part.Length == 0 || part is "." or ".." || part.EndsWith(' ') || part.EndsWith('.')))
            throw new InvalidDataException(Failure);
        var file = Path.GetFullPath(Path.Combine(root, name.Replace('/', Path.DirectorySeparatorChar)));
        if (!file.StartsWith(root + Path.DirectorySeparatorChar, OperatingSystem.IsWindows() ? StringComparison.OrdinalIgnoreCase : StringComparison.Ordinal))
            throw new InvalidDataException(Failure);
        NoLinks(file);
        return file;
    }

    internal static Binding? Resolve(string home, string? configuredRoot = null, bool verifyFiles = true)
    {
        home = AppPaths.SafeDirectory(home); NoLinks(home);
        var configured = configuredRoot ?? Environment.GetEnvironmentVariable("Q_PET_SUITE_ROOT");
        if (string.IsNullOrWhiteSpace(configured)) configured = Text(Read(Path.Combine(home, "suite-location.json"))?["root"]);
        if (string.IsNullOrWhiteSpace(configured) && File.Exists(Path.Combine(home, "suite", "state", "install.json")))
            configured = Path.Combine(home, "suite");
        if (string.IsNullOrWhiteSpace(configured)) return Legacy("", home);
        var root = AppPaths.SafeDirectory(configured);
        if (!File.Exists(Path.Combine(root, "state", "install.json")) &&
            !File.Exists(Path.Combine(root, "state", "local-upstream-active.json"))) return Legacy("", home);
        var anchor = LocalUpstreamUpdate.ResolveAnchor(root);
        var selected = AtRoot(LocalUpstreamUpdate.ResolveActive(anchor), home, verifyFiles);
        var pointer = Read(Path.Combine(anchor, "state", "local-upstream-active.json"));
        if (pointer is not null && (selected is null || selected.SourceCommit != Text(pointer["sourceCommit"])))
            throw new InvalidDataException(Failure);
        return selected;
    }

    internal static Binding? AtRoot(string root, string home, bool verifyFiles = true)
    {
        root = AppPaths.SafeDirectory(root); home = AppPaths.SafeDirectory(home);
        NoLinks(root); NoLinks(home);
        var installation = Read(Path.Combine(root, "state", "install.json"));
        if (installation is null || !Version(installation) || !Same(Absolute(installation["root"]), root) ||
            !Same(Absolute(installation["qpetHome"]), home) || File.Exists(Path.Combine(root, "state", "relocation-pending.json")))
            throw new InvalidDataException(Failure);
        var manifest = Read(Path.Combine(root, "state", "qpet-program.json"));
        if (manifest is null)
        {
            var anchor = Text(installation["localUpdateRoot"]);
            if (anchor.Length > 0 && !Same(anchor, root)) throw new InvalidDataException(Failure);
            return Legacy(root, home);
        }
        var program = Path.Combine(root, "apps", "qpet"); var commit = Text(manifest["sourceCommit"]);
        if (!Version(manifest) || !Commit.IsMatch(commit) || commit != Text(installation["repositoryCommit"]) ||
            !Same(Absolute(manifest["root"]), root) || !Same(Absolute(manifest["qpetHome"]), home) ||
            !Same(Absolute(manifest["programRoot"]), program) || Text(manifest["assembly"]) != "panel/QPet.Panel.dll" ||
            Text(manifest["desktop"]) != "desktop" || manifest["files"] is not JsonObject hashes || hashes.Count is < 10 or > 25000)
            throw new InvalidDataException(Failure);
        var dotnet = Absolute(manifest["dotnet"]); NoLinks(dotnet);
        if (!dotnet.StartsWith(Path.Combine(root, "runtime") + Path.DirectorySeparatorChar,
                OperatingSystem.IsWindows() ? StringComparison.OrdinalIgnoreCase : StringComparison.Ordinal) ||
            !Path.GetFileName(dotnet).Equals("dotnet.exe", StringComparison.OrdinalIgnoreCase) || !File.Exists(dotnet) ||
            !Hash.IsMatch(Text(manifest["dotnetSha256"]))) throw new InvalidDataException(Failure);
        var entries = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
        foreach (var entry in hashes)
        {
            if (!entries.Add(entry.Key) || !Hash.IsMatch(Text(entry.Value))) throw new InvalidDataException(Failure);
            var file = Relative(program, entry.Key);
            if (!File.Exists(file) || verifyFiles && Digest(file) != Text(entry.Value)) throw new InvalidDataException(Failure);
        }
        if (!RequiredFiles.All(entries.Contains)) throw new InvalidDataException(Failure);
        if (verifyFiles)
        {
            if (Digest(dotnet) != Text(manifest["dotnetSha256"])) throw new InvalidDataException(Failure);
            var actual = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
            var directories = new Stack<string>(); directories.Push(program);
            while (directories.TryPop(out var directory))
                foreach (var file in Directory.EnumerateFileSystemEntries(directory))
                {
                    NoLinks(file);
                    if (Directory.Exists(file)) directories.Push(file);
                    else actual.Add(Path.GetRelativePath(program, file).Replace('\\', '/'));
                }
            if (!actual.SetEquals(entries)) throw new InvalidDataException(Failure);
        }
        var assembly = Relative(program, "panel/QPet.Panel.dll"); var desktop = Path.Combine(program, "desktop");
        var runtime = Read(Path.Combine(desktop, "runtime.json"));
        if (runtime is null || !Same(Absolute(runtime["assembly"]), assembly) || !Same(Absolute(runtime["dotnet"]), dotnet) ||
            !Same(Absolute(runtime["qpetHome"]), home) ||
            !Same(Absolute(runtime["qpetProgramManifest"]), Path.Combine(root, "state", "qpet-program.json")))
            throw new InvalidDataException(Failure);
        return new(root, home, program, assembly, desktop, dotnet, commit, false);
    }

    private static Binding? Legacy(string root, string home)
    {
        var desktop = Path.Combine(home, "desktop"); var runtime = Read(Path.Combine(desktop, "runtime.json"));
        if (runtime is null) return null;
        var assembly = Absolute(runtime["assembly"]); var dotnet = Absolute(runtime["dotnet"]);
        NoLinks(assembly); NoLinks(dotnet);
        if (!assembly.StartsWith(Path.Combine(home, "builds") + Path.DirectorySeparatorChar,
                OperatingSystem.IsWindows() ? StringComparison.OrdinalIgnoreCase : StringComparison.Ordinal) ||
            Path.GetFileName(assembly) != "QPet.Panel.dll" || !File.Exists(assembly) ||
            !Path.GetFileName(dotnet).Equals("dotnet.exe", StringComparison.OrdinalIgnoreCase) || !File.Exists(dotnet) ||
            Text(runtime["qpetHome"]).Length > 0 && !Same(Absolute(runtime["qpetHome"]), home))
            throw new InvalidDataException(Failure);
        return new(root, home, home, assembly, desktop, dotnet, "", true);
    }

    internal static ProcessStartInfo? ForwardStart(string home, string currentAssembly, string[] arguments)
    {
        if (arguments is ["--stop-panel"]) return null;
        home = AppPaths.SafeDirectory(home);
        // Only the retained installed entry is a bootstrap. Direct candidate
        // commands must still execute the exact build under isolated smoke data
        // before activation; the update worker validates that binding itself.
        if (!Path.GetFullPath(currentAssembly).StartsWith(Path.Combine(home, "builds") + Path.DirectorySeparatorChar,
                OperatingSystem.IsWindows() ? StringComparison.OrdinalIgnoreCase : StringComparison.Ordinal)) return null;
        var selected = Resolve(home);
        if (selected is null || Same(selected.Assembly, currentAssembly)) return null;
        var start = new ProcessStartInfo(selected.Dotnet) { UseShellExecute = false, WorkingDirectory = Path.GetDirectoryName(selected.Assembly)! };
        start.ArgumentList.Add(selected.Assembly);
        foreach (var argument in arguments) start.ArgumentList.Add(argument);
        start.Environment["Q_PET_HOME"] = selected.Home;
        start.Environment["DOTNET_ROOT"] = Path.GetDirectoryName(selected.Dotnet)!;
        if (selected.Root.Length > 0) start.Environment["Q_PET_SUITE_ROOT"] = selected.Root;
        return start;
    }

    internal static async Task<int?> ForwardAsync(string[] arguments)
    {
        var start = ForwardStart(AppPaths.Home, typeof(ProgramGeneration).Assembly.Location, arguments);
        if (start is null) return null;
        using var process = Process.Start(start) ?? throw new IOException(Failure);
        await process.WaitForExitAsync();
        return process.ExitCode;
    }
}
