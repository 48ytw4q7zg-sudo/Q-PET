using System.Security.Cryptography;
using System.Text.Json;
using System.Text.Json.Nodes;
using QPet;

internal static class ProgramGenerationChecks
{
    internal static void Run(string temporary, Action<bool, string> check)
    {
        var directory = Path.Combine(temporary, "program-generations");
        var home = Path.Combine(directory, "personal-home");
        var anchor = Path.Combine(directory, "suite");
        var job = new string('a', 32); var commit = new string('b', 40);
        var candidate = Path.Combine(anchor, "updates", job, "suite");
        var program = Path.Combine(candidate, "apps", "qpet");
        var dotnet = Path.Combine(candidate, "runtime", "dotnet", "10.0.100", "dotnet.exe");
        var assembly = Path.Combine(program, "panel", "QPet.Panel.dll");
        var desktop = Path.Combine(program, "desktop");
        var legacyAssembly = Path.Combine(home, "builds", "retained", "QPet.Panel.dll");
        var legacyDotnet = Path.Combine(directory, "system-dotnet", "dotnet.exe");
        var manifestFile = Path.Combine(candidate, "state", "qpet-program.json");
        var pointerFile = Path.Combine(anchor, "state", "local-upstream-active.json");
        void Text(string file, string value) { Directory.CreateDirectory(Path.GetDirectoryName(file)!); File.WriteAllText(file, value); }
        void Json(string file, object value) => Text(file, JsonSerializer.Serialize(value));
        string Hash(string file) => Convert.ToHexString(SHA256.HashData(File.ReadAllBytes(file))).ToLowerInvariant();
        void Reject(Action action, string note)
        {
            var rejected = false;
            try { action(); }
            catch (Exception error) when (error is IOException or InvalidDataException or ArgumentException or System.Text.Json.JsonException or SuiteOperationException)
            { rejected = true; }
            check(rejected, note);
        }

        Text(legacyAssembly, "retained original program"); Text(legacyDotnet, "legacy .NET host");
        Text(Path.Combine(home, "desktop", "node_modules", "electron", "dist", "electron.exe"), "retained Electron");
        Json(Path.Combine(home, "desktop", "runtime.json"), new { assembly = legacyAssembly, dotnet = legacyDotnet, qpetHome = home });
        Json(Path.Combine(home, "suite-location.json"), new { schemaVersion = 1, root = anchor });
        Json(Path.Combine(anchor, "state", "install.json"), new { schemaVersion = 1, root = anchor, qpetHome = home });
        foreach (var file in new[] { "pet-state.json", "social/settings.json", "social/memory/active.json", "desktop-window.json", "desktop-profile/Preferences", "custom-live2d/model3.json" })
            Text(Path.Combine(home, file), "private byte-preserved fixture: " + file);
        var privateBefore = Directory.GetFiles(home, "*", SearchOption.AllDirectories).ToDictionary(file => file, Hash);

        var old = ProgramGeneration.Resolve(home, anchor)!;
        check(old.Legacy && old.Assembly == legacyAssembly && old.Home == home, "legacy generation resolves its retained panel and stable personal home");
        check(ProgramGeneration.ForwardStart(home, legacyAssembly, ["--url"]) is null, "retained entry does not recursively forward to itself");

        Json(Path.Combine(candidate, "state", "install.json"), new { schemaVersion = 1, root = candidate, qpetHome = home, localUpdateRoot = anchor, repositoryCommit = commit });
        Json(Path.Combine(candidate, "state", "local-upstream-owner.json"), new { schemaVersion = 1, anchorRoot = anchor, generation = job });
        Text(dotnet, "candidate private .NET host");
        var files = new Dictionary<string, string>();
        foreach (var file in new[] { "panel/QPet.Panel.dll", "panel/QPet.Panel.deps.json", "panel/QPet.Panel.runtimeconfig.json",
            "desktop/package.json", "desktop/main.cjs", "desktop/program-generation.cjs", "desktop/preload.cjs", "desktop/window-geometry.cjs",
            "desktop/node_modules/electron/dist/electron.exe" })
        {
            var path = Path.Combine(program, file); Text(path, "candidate " + file); files[file] = Hash(path);
        }
        Json(Path.Combine(desktop, "runtime.json"), new { assembly, dotnet, qpetHome = home, qpetProgramManifest = manifestFile });
        files["desktop/runtime.json"] = Hash(Path.Combine(desktop, "runtime.json"));
        var manifest = JsonSerializer.SerializeToNode(new { schemaVersion = 1, sourceCommit = commit, root = candidate, qpetHome = home,
            programRoot = program, assembly = "panel/QPet.Panel.dll", desktop = "desktop", dotnet, dotnetSha256 = Hash(dotnet), files })!.AsObject();
        Json(manifestFile, manifest);
        check(ProgramGeneration.AtRoot(candidate, home) is { Legacy: false } built && built.Assembly == assembly && built.Dotnet == dotnet,
            "unpublished candidate resolves to its own built panel and private .NET runtime");
        check(ProgramGeneration.Resolve(home, anchor)!.Assembly == legacyAssembly, "building a candidate does not select it or change the retained program");

        var pointer = new { schemaVersion = 1, anchorRoot = anchor, activeRoot = candidate, previousRoot = anchor, qpetHome = home,
            generation = job, sourceCommit = commit, activatedAt = DateTimeOffset.UtcNow.ToString("O") };
        Json(pointerFile, pointer);
        var selected = ProgramGeneration.Resolve(home)!;
        check(selected is { Legacy: false } && selected.Root == candidate && selected.Desktop == desktop && selected.Home == home,
            "the existing suite pointer selects both the desktop and panel without moving personal data");
        check(ProgramGeneration.Resolve(home, candidate)!.Assembly == assembly, "a candidate restart follows its verified anchor and current active pointer");
        var priorHome = Environment.GetEnvironmentVariable("Q_PET_HOME");
        var priorRoot = Environment.GetEnvironmentVariable("Q_PET_SUITE_ROOT");
        try
        {
            Environment.SetEnvironmentVariable("Q_PET_HOME", home); Environment.SetEnvironmentVariable("Q_PET_SUITE_ROOT", anchor);
            check(AppPaths.Desktop == desktop && DesktopLauncher.Installed, "desktop status and launcher share the selected generation");
            var launch = ProgramGeneration.ForwardStart(home, legacyAssembly, ["--use-model", "model with spaces.model3.json"])!;
            check(launch.FileName == dotnet && launch.ArgumentList.SequenceEqual(new[] { assembly, "--use-model", "model with spaces.model3.json" }) && !launch.UseShellExecute,
                "retained panel forwarding uses the verified private host and preserves argument boundaries");
            check(launch.Environment["Q_PET_HOME"] == home && launch.Environment["Q_PET_SUITE_ROOT"] == candidate &&
                launch.Environment["DOTNET_ROOT"] == Path.GetDirectoryName(dotnet),
                "retained panel forwarding keeps the user's home and selected component generation");
            check(ProgramGeneration.ForwardStart(home, legacyAssembly, ["--stop-panel"]) is null,
                "exact stop-panel keeps its original process boundary during recovery");
            check(ProgramGeneration.ForwardStart(home, assembly, ["--serve"]) is null,
                "direct candidate smoke commands execute that candidate before activation");
        }
        finally { Environment.SetEnvironmentVariable("Q_PET_HOME", priorHome); Environment.SetEnvironmentVariable("Q_PET_SUITE_ROOT", priorRoot); }

        void BadManifest(Action<JsonObject> change, string note)
        {
            var bad = manifest.DeepClone().AsObject(); change(bad); Json(manifestFile, bad);
            try { Reject(() => ProgramGeneration.Resolve(home, anchor), note); }
            finally { Json(manifestFile, manifest); }
        }
        BadManifest(value => value["schemaVersion"] = 2, "unknown program-manifest schema fails closed");
        BadManifest(value => value["sourceCommit"] = new string('c', 40), "program source SHA must match its installed candidate source");
        BadManifest(value => value["qpetHome"] = directory, "candidate cannot redirect the personal home");
        BadManifest(value => value["dotnet"] = legacyDotnet, "candidate cannot substitute a global or older .NET host");
        BadManifest(value => value["dotnetSha256"] = new string('0', 64), "candidate .NET host bytes are checked before launch");
        BadManifest(value => value["files"]!["../outside.dll"] = new string('0', 64), "program inventory cannot escape the candidate directory");
        BadManifest(value => value["files"]!["desktop/main.cjs"] = new string('0', 64), "desktop startup code must match the verified file digest");
        BadManifest(value => value["files"]!.AsObject().Remove("desktop/preload.cjs"), "required desktop support files cannot be omitted from the inventory");
        Text(Path.Combine(program, "unreviewed.dll"), "extra executable");
        Reject(() => ProgramGeneration.Resolve(home, anchor), "extra program files invalidate a generation instead of executing them");
        File.Delete(Path.Combine(program, "unreviewed.dll"));
        var previousAssembly = File.ReadAllText(assembly); Text(assembly, "tampered candidate panel");
        Reject(() => ProgramGeneration.Resolve(home, anchor), "a changed panel is rejected after pointer publication");
        File.Delete(pointerFile);
        check(ProgramGeneration.Resolve(home, candidate)!.Assembly == legacyAssembly,
            "restoring the previous pointer recovers the original executable after candidate validation fails");
        Text(assembly, previousAssembly); Json(pointerFile, pointer);
        File.Move(manifestFile, manifestFile + ".held");
        Reject(() => ProgramGeneration.Resolve(home, anchor), "a candidate missing its manifest never silently launches the home program");
        File.Move(manifestFile + ".held", manifestFile);
        var wrongPointer = JsonSerializer.SerializeToNode(pointer)!.AsObject(); wrongPointer["sourceCommit"] = new string('d', 40); Json(pointerFile, wrongPointer);
        Reject(() => ProgramGeneration.Resolve(home, anchor), "activation pointer SHA must match the selected program SHA");
        Json(pointerFile, pointer);

        Text(Path.Combine(home, "social", "new-conversation.json"), "conversation after activation");
        Text(Path.Combine(candidate, "instances", "maibot", "new-history.json"), "component conversation after activation");
        File.Delete(pointerFile);
        var restored = ProgramGeneration.Resolve(home, candidate)!;
        check(restored.Legacy && restored.Assembly == legacyAssembly && restored.Desktop == Path.Combine(home, "desktop"),
            "rollback and a later restart select both retained original program paths");
        check(File.ReadAllText(Path.Combine(home, "social", "new-conversation.json")) == "conversation after activation" &&
            File.ReadAllText(Path.Combine(candidate, "instances", "maibot", "new-history.json")) == "component conversation after activation" &&
            File.Exists(assembly), "rollback retains data and candidate files created after activation");
        check(privateBefore.All(entry => File.Exists(entry.Key) && Hash(entry.Key) == entry.Value),
            "program preparation, activation, failure and rollback leave all existing personal-home bytes unchanged");
    }
}
