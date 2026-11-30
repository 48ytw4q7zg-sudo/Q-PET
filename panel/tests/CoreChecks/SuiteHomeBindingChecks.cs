using System.Diagnostics;
using System.Reflection;
using System.Text.Json;
using QPet;

internal static class SuiteHomeBindingChecks
{
    internal static async Task RunAsync(string root, Action<bool, string> check)
    {
        var home = Directory.CreateDirectory(Path.Combine(root, "program-home")).FullName;
        var data = Directory.CreateDirectory(Path.Combine(root, "external-panel-data")).FullName;
        var anchor = Path.Combine(root, "home-bound-suite");
        var unrelated = Path.Combine(root, "data-marker-unrelated-suite");
        var repository = Path.Combine(root, "home-binding-source");
        void Write(string file, object value)
        {
            Directory.CreateDirectory(Path.GetDirectoryName(file)!);
            File.WriteAllText(file, JsonSerializer.Serialize(value));
        }
        var location = Path.Combine(home, "suite-location.json");
        Write(location, new { root = anchor });
        Write(Path.Combine(data, "suite-location.json"), new { root = unrelated });
        var privateFile = Path.Combine(data, "social", "settings.json");
        Write(privateFile, new { future = new { choice = "keep external personal settings" } });
        var privateBytes = File.ReadAllBytes(privateFile);
        Write(Path.Combine(anchor, "state", "owner.json"), new { schemaVersion = 1, application = "Q-PET Suite" });
        Write(Path.Combine(anchor, "state", "install.json"), new
        {
            schemaVersion = 1, sourceMode = "Vendor", root = anchor, qpetHome = home, repository
        });
        var entry = Path.Combine(repository, "tools", "Update-QPetSuite.ps1");
        Directory.CreateDirectory(Path.Combine(repository, "tools", "upstream"));
        File.WriteAllText(entry, "# Fixed test entry; no PowerShell process is executed.");
        File.WriteAllText(Path.Combine(repository, "tools", "upstream", "local_update.py"), "PLAN_PROTOCOL = 1\nWHOLE_SUITE_PROTOCOL = 1\n");

        var previousSuite = Environment.GetEnvironmentVariable("Q_PET_SUITE_ROOT");
        var previousData = Environment.GetEnvironmentVariable("Q_PET_DATA_DIR");
        var previousHome = Environment.GetEnvironmentVariable("Q_PET_HOME");
        try
        {
            Environment.SetEnvironmentVariable("Q_PET_SUITE_ROOT", null);
            Environment.SetEnvironmentVariable("Q_PET_DATA_DIR", data);
            Environment.SetEnvironmentVariable("Q_PET_HOME", home);
            using var suite = new CompanionSuite(data, AppPaths.Home);
            check(suite.AnchorRoot == anchor && suite.Root == anchor,
                "an external data marker cannot replace the program home's installed suite");
            File.Delete(location);
            check(suite.AnchorRoot == Path.Combine(home, "suite"),
                "without a home marker the suite fallback remains under program home, not external data");
            Write(location, new { root = anchor });
            using (var isolated = new CompanionSuite(data))
                check(isolated.AnchorRoot == unrelated, "single-directory fixtures preserve their existing isolated suite binding");

            // Inspect the controller actually constructed by CompanionSuite.
            // Only OS/process dependencies are replaced; its installed roots,
            // protocol validation and real argument construction still execute.
            const BindingFlags flags = BindingFlags.Instance | BindingFlags.NonPublic;
            var update = (LocalUpstreamUpdate)typeof(CompanionSuite).GetMethod("Updates", flags)!.Invoke(suite, null)!;
            var launches = new List<ProcessStartInfo>();
            string? inheritedDataAtLaunch = null;
            typeof(LocalUpstreamUpdate).GetField("supported", flags)!.SetValue(update, true);
            typeof(LocalUpstreamUpdate).GetField("inspect", flags)!.SetValue(update,
                (Func<LocalUpstreamUpdate.WorkerIdentity, LocalUpstreamUpdate.WorkerState>)(_ => LocalUpstreamUpdate.WorkerState.Gone));
            typeof(LocalUpstreamUpdate).GetField("launch", flags)!.SetValue(update,
                (Func<ProcessStartInfo, Task<LocalUpstreamUpdate.WorkerIdentity>>)(start =>
                {
                    launches.Add(start);
                    inheritedDataAtLaunch = Environment.GetEnvironmentVariable("Q_PET_DATA_DIR");
                    return Task.FromResult(new LocalUpstreamUpdate.WorkerIdentity(7301, DateTimeOffset.UtcNow, start.FileName));
                }));
            check(update.Get() is { Available: true, Status: "idle" },
                "the home-bound installed updater remains available with external panel data");
            var state = await update.PreviewAsync("stable", CancellationToken.None);
            var arguments = launches.Single().ArgumentList.ToArray();
            var homeIndex = Array.IndexOf(arguments, "-QPetHome");
            check(state.Action == "preview" && homeIndex >= 0 && arguments[homeIndex + 1] == home &&
                arguments.Contains("-Preview") && arguments.Contains("-Mode") && arguments.Contains("stable") &&
                !arguments.Contains(data) && launches[0].WorkingDirectory == anchor && inheritedDataAtLaunch == data,
                "component preview launches the fixed updater with program home while external panel data remains inherited");
            check(Environment.GetEnvironmentVariable("Q_PET_DATA_DIR") == data && File.ReadAllBytes(privateFile).SequenceEqual(privateBytes) &&
                !File.Exists(Path.Combine(home, "social", "settings.json")),
                "resolving and launching the updater neither relocates nor rewrites the external personal settings");
        }
        finally
        {
            Environment.SetEnvironmentVariable("Q_PET_SUITE_ROOT", previousSuite);
            Environment.SetEnvironmentVariable("Q_PET_DATA_DIR", previousData);
            Environment.SetEnvironmentVariable("Q_PET_HOME", previousHome);
        }
    }
}
