using System.Text.Json;
using System.Text.RegularExpressions;
using System.Security.Cryptography;

namespace QPet;

// Every serving panel and desktop helper holds a read lease for its lifetime.
// A stopped transaction obtains a writer before copying or moving any program
// or personal files. The durable guard also blocks reopen after worker death.
internal static class ProgramLease
{
    internal const int Protocol = 1;
    private const string Blocked = "Q-PET 正在更新或等待恢复；请从套件更新入口完成恢复后重新打开。";

    private static void NoLinks(string path)
    {
        for (var item = Path.GetFullPath(path); item is not null; item = Path.GetDirectoryName(item))
            if ((File.Exists(item) || Directory.Exists(item)) && (File.GetAttributes(item) & FileAttributes.ReparsePoint) != 0)
                throw new IOException(Blocked);
    }

    internal sealed record ActiveProgram(string Assembly, string Dotnet);

    internal static ActiveProgram? ResolveActive(string home)
    {
        var runtime = Path.Combine(home, "desktop", "runtime.json");
        NoLinks(runtime);
        if (!File.Exists(runtime)) return null; // Uninstalled development/test entry.
        if (new FileInfo(runtime).Length > 65536) throw new IOException(Blocked);
        try
        {
            using var parsed = JsonDocument.Parse(File.ReadAllText(runtime));
            var value = parsed.RootElement;
            if (value.ValueKind != JsonValueKind.Object ||
                !value.TryGetProperty("programLeaseProtocol", out var lease) || !lease.TryGetInt32(out var lp) || lp != Protocol ||
                !value.TryGetProperty("activeProgramProtocol", out var active) || !active.TryGetInt32(out var ap) || ap != Protocol ||
                !value.TryGetProperty("assembly", out var assemblyValue) || assemblyValue.ValueKind != JsonValueKind.String ||
                !value.TryGetProperty("dotnet", out var hostValue) || hostValue.ValueKind != JsonValueKind.String ||
                !value.TryGetProperty("assemblySha256", out var hashValue) || hashValue.ValueKind != JsonValueKind.String)
                throw new IOException(Blocked);
            var assembly = Path.GetFullPath(assemblyValue.GetString()!);
            var host = Path.GetFullPath(hostValue.GetString()!);
            var comparison = OperatingSystem.IsWindows() ? StringComparison.OrdinalIgnoreCase : StringComparison.Ordinal;
            if (!Path.IsPathFullyQualified(assemblyValue.GetString()!) || !Path.IsPathFullyQualified(hostValue.GetString()!) ||
                !assembly.StartsWith(Path.Combine(Path.GetFullPath(home), "builds") + Path.DirectorySeparatorChar, comparison) ||
                Path.GetFileName(assembly) != "QPet.Panel.dll" || !string.Equals(Path.GetFileName(host), "dotnet.exe", StringComparison.OrdinalIgnoreCase))
                throw new IOException(Blocked);
            NoLinks(assembly); NoLinks(host);
            if (!File.Exists(assembly) || !File.Exists(host)) throw new IOException(Blocked);
            using var bytes = File.OpenRead(assembly);
            if (!string.Equals(Convert.ToHexString(SHA256.HashData(bytes)), hashValue.GetString(), StringComparison.OrdinalIgnoreCase))
                throw new IOException(Blocked);
            return new(assembly, host);
        }
        catch (Exception error) when (error is JsonException or ArgumentException or InvalidOperationException)
        { throw new IOException(Blocked); }
    }

    internal static FileStream Acquire(string home, string assembly, string? token = null)
    {
        var lease = Path.Combine(home, "program-start.lock");
        var guard = Path.Combine(home, "program-update.json");
        NoLinks(lease); NoLinks(guard);
        Directory.CreateDirectory(home);
        // FileShare.Read is intentional: several program readers coexist, but
        // the Python updater's read/write file handle cannot coexist with one.
        var handle = new FileStream(lease, FileMode.OpenOrCreate, FileAccess.Read, FileShare.Read);
        try
        {
            // The active program may have changed after an older launcher
            // resolved it. Recheck while holding the reader that prevents any
            // concurrent program replacement; otherwise a completed update
            // could leave an old launcher serving from its retained assembly.
            if (ResolveActive(home) is { } active && !string.Equals(active.Assembly, Path.GetFullPath(assembly),
                OperatingSystem.IsWindows() ? StringComparison.OrdinalIgnoreCase : StringComparison.Ordinal))
                throw new IOException(Blocked);
            // Inspect after acquiring, so a concurrent updater either sees
            // this reader before taking its writer or blocks this acquisition.
            if (File.Exists(guard))
            {
                if (new FileInfo(guard).Length > 65536) throw new IOException(Blocked);
                using var parsed = JsonDocument.Parse(File.ReadAllText(guard));
                var value = parsed.RootElement;
                if (value.ValueKind != JsonValueKind.Object ||
                    !value.TryGetProperty("schemaVersion", out var schema) || !schema.TryGetInt32(out var protocol) || protocol != Protocol ||
                    !value.TryGetProperty("jobId", out var job) || job.ValueKind != JsonValueKind.String ||
                    !Regex.IsMatch(job.GetString() ?? "", "^[a-f0-9]{32}$", RegexOptions.CultureInvariant) ||
                    token is null || !Regex.IsMatch(token, "^[a-f0-9]{64}$", RegexOptions.CultureInvariant) ||
                    !value.TryGetProperty("token", out var expected) || expected.ValueKind != JsonValueKind.String || expected.GetString() != token ||
                    !value.TryGetProperty("assembly", out var allowed) || allowed.ValueKind != JsonValueKind.String ||
                    !Path.IsPathFullyQualified(allowed.GetString()!) ||
                    !string.Equals(Path.GetFullPath(allowed.GetString()!), Path.GetFullPath(assembly),
                        OperatingSystem.IsWindows() ? StringComparison.OrdinalIgnoreCase : StringComparison.Ordinal))
                    throw new IOException(Blocked);
            }
            return handle;
        }
        catch
        {
            handle.Dispose();
            throw new IOException(Blocked);
        }
    }
}
