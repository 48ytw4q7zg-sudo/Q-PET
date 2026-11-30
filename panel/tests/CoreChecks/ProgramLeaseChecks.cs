using System.Text.Json;
using System.Security.Cryptography;
using QPet;

internal static class ProgramLeaseChecks
{
    internal static void Run(string root, Action<bool, string> check)
    {
        var home = Path.Combine(root, "program-leases");
        Directory.CreateDirectory(home);
        var assembly = Path.Combine(home, "builds", "current", "QPet.Panel.dll");
        var guard = Path.Combine(home, "program-update.json");
        var token = new string('a', 64);
        bool Refuses(string? permit = null, string? executable = null)
        {
            try { using var ignored = ProgramLease.Acquire(home, executable ?? assembly, permit); return false; }
            catch (IOException) { return true; }
        }
        using (var first = ProgramLease.Acquire(home, assembly))
        using (var second = ProgramLease.Acquire(home, assembly))
        {
            check(first.CanRead && second.CanRead, "panel and desktop can hold simultaneous read leases");
            var denied = false;
            try { using var writer = new FileStream(Path.Combine(home, "program-start.lock"), FileMode.Open, FileAccess.ReadWrite, FileShare.None); }
            catch (IOException) { denied = true; }
            check(denied, "a live program lease blocks a competing program writer");
        }
        using (var writer = new FileStream(Path.Combine(home, "program-start.lock"), FileMode.Open, FileAccess.ReadWrite, FileShare.None))
            check(Refuses(), "an updater writer blocks a new program reader before startup");
        File.WriteAllText(guard, JsonSerializer.Serialize(new { schemaVersion = 1, jobId = new string('b', 32), token, assembly }));
        check(Refuses() && Refuses(new string('c', 64)), "a durable update guard blocks ordinary reopening and stale transaction permits after a crash");
        check(Refuses(token, Path.Combine(home, "builds", "old", "QPet.Panel.dll")), "a restart permit authorizes only the exact selected program assembly");
        using (var permitted = ProgramLease.Acquire(home, assembly, token))
            check(permitted.CanRead, "the transaction can restart its precisely selected program before releasing the durable guard");
        File.WriteAllText(guard, "{malformed");
        check(Refuses(token), "a corrupt recovery guard fails closed without permitting program startup");
        File.Delete(guard);
        check(!Refuses(), "a completed transaction releases ordinary program startup");
        Directory.CreateDirectory(Path.GetDirectoryName(assembly)!);
        File.WriteAllText(assembly, "active program fixture");
        var host = Path.Combine(home, "runtime", "dotnet.exe");
        Directory.CreateDirectory(Path.GetDirectoryName(host)!);
        File.WriteAllText(host, "host fixture");
        Directory.CreateDirectory(Path.Combine(home, "desktop"));
        var runtime = Path.Combine(home, "desktop", "runtime.json");
        File.WriteAllText(runtime, JsonSerializer.Serialize(new { programLeaseProtocol = 1, activeProgramProtocol = 1,
            assembly, dotnet = host, assemblySha256 = Convert.ToHexString(SHA256.HashData(File.ReadAllBytes(assembly))).ToLowerInvariant() }));
        check(ProgramLease.ResolveActive(home) is { } selected && selected.Assembly == assembly && selected.Dotnet == host,
            "a retained launcher resolves the current installed program and host from verified active metadata");
        var prior = Path.Combine(home, "builds", "retained", "QPet.Panel.dll");
        check(Refuses(executable: prior), "a retained launcher cannot acquire a reader for a superseded assembly after an update cleared its guard");
        using (var activeReader = ProgramLease.Acquire(home, assembly))
            check(activeReader.CanRead, "a long-lived MCP request can lease the freshly resolved active assembly");
        File.WriteAllText(assembly, "changed outside installer");
        var changed = false;
        try { ProgramLease.ResolveActive(home); } catch (IOException) { changed = true; }
        check(changed, "a retained launcher refuses modified current program bytes rather than executing them");
    }
}
