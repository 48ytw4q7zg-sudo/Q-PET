using System.Diagnostics;
using System.Text.Json;
using System.Text.Json.Nodes;
using QPet.Social;

// Real file selection and the production Python/SQLite importer. All data and
// environment overrides are temporary fixtures; no account profile is read.
internal static class SwitchPersistenceChecks
{
    private static readonly JsonSerializerOptions Json = new(JsonSerializerDefaults.Web);
    private static JsonNode Extra() => JsonNode.Parse("""{"private":"switch-extension-fixture","nested":[null,true,17,{"字体":"蓝鲸"}]}""")!;
    private static bool Preserved(JsonNode? value) => JsonNode.DeepEquals(value, Extra());
    private static JsonObject Read(string path) => JsonNode.Parse(File.ReadAllBytes(path))!.AsObject();
    private static void Write(string path, JsonObject value)
    {
        Directory.CreateDirectory(Path.GetDirectoryName(path)!);
        File.WriteAllText(path, value.ToJsonString());
    }

    internal static async Task RunAsync(string root, Action<bool, string> check)
    {
        var failures = new List<string>();
        void Probe(bool passed, string note)
        {
            if (passed) check(true, note);
            else { failures.Add(note); Console.WriteLine("FAIL " + note); }
        }
        var directory = Path.Combine(root, "switch-persistence");
        Directory.CreateDirectory(directory);
        var paths = (Environment.GetEnvironmentVariable("PATH") ?? "").Split(Path.PathSeparator)
            .Select(p => p.Trim('"')).Where(Path.IsPathFullyQualified);
        var python = paths.SelectMany(p => (OperatingSystem.IsWindows() ? new[] { "python.exe" } : new[] { "python3", "python" })
            .Select(name => Path.Combine(p, name))).First(File.Exists);
        if (!OperatingSystem.IsWindows())
        {
            var alias = Path.Combine(directory, "python.exe");
            // The real list importer does not read stdin and may exit before
            // the caller writes to its pipe. Enforce the no-body protocol,
            // then exec the actual interpreter/importer and SQLite fixture.
            var interpreter = python;
            File.WriteAllText(alias, "#!" + interpreter + "\n" +
                "import os, sys\n" +
                "if sys.argv[-1:] == ['list'] and sys.stdin.buffer.read():\n" +
                "    sys.stderr.write('The list operation must not receive a request body.\\n')\n" +
                "    sys.exit(77)\n" +
                "os.execv(" + JsonSerializer.Serialize(interpreter) + ", [" + JsonSerializer.Serialize(interpreter) + ", *sys.argv[1:]])\n");
            File.SetUnixFileMode(alias, UnixFileMode.UserRead | UnixFileMode.UserWrite | UnixFileMode.UserExecute);
            python = alias;
        }
        var suite = Path.Combine(directory, "suite");
        Write(Path.Combine(suite, "state", "install.json"), new()
        {
            ["schemaVersion"] = 1, ["paths"] = new JsonObject { ["python"] = Path.GetFullPath(python) }
        });
        var db = Path.GetFullPath(Path.Combine(directory, "cc-switch.db"));
        var setup = new ProcessStartInfo(python) { UseShellExecute = false, RedirectStandardOutput = true, RedirectStandardError = true };
        foreach (var arg in new[] { "-I", "-c", """
            import json, sqlite3, sys
            c = sqlite3.connect(sys.argv[1])
            c.execute('CREATE TABLE providers(id TEXT, app_type TEXT, name TEXT, settings_config TEXT)')
            config = {'baseUrl':'http://127.0.0.1:8317/v1','api':'openai-completions',
                      'apiKey':'synthetic-import-fixture','models':[{'id':'fixture-model','maxTokens':8192,'cost':{'input':2}}]}
            c.execute('INSERT INTO providers VALUES(?,?,?,?)', ('fixture','pi','Imported fixture',json.dumps(config)))
            c.commit(); c.close()
            """, db }) setup.ArgumentList.Add(arg);
        using (var process = Process.Start(setup)!)
        {
            await process.WaitForExitAsync();
            check(process.ExitCode == 0, "isolated CC Switch SQLite fixture created");
        }
        var previousSuite = Environment.GetEnvironmentVariable("Q_PET_SUITE_ROOT");
        var previousDb = Environment.GetEnvironmentVariable("Q_PET_CC_SWITCH_DB");
        Environment.SetEnvironmentVariable("Q_PET_SUITE_ROOT", suite);
        Environment.SetEnvironmentVariable("Q_PET_CC_SWITCH_DB", db);
        try
        {
            foreach (var legacy in new[] { true, false })
            {
                var home = Path.Combine(directory, "profile-" + legacy);
                var path = Path.Combine(home, "cc-switch-providers.json");
                var row = new JsonObject
                {
                    ["app"] = "pi", ["id"] = "fixture", ["name"] = "Prior fixture",
                    ["baseUrl"] = "http://127.0.0.1:8317/v1", ["api"] = "openai-completions",
                    ["defaultModel"] = "fixture-model", ["enabled"] = true, ["reason"] = "", ["fingerprint"] = "fixture",
                    ["models"] = new JsonArray(new JsonObject { ["id"] = "fixture-model", ["maxTokens"] = 4096,
                        ["futurePrivate"] = Extra(), ["cost"] = new JsonObject { ["input"] = 1, ["futurePrivate"] = Extra() } }),
                    ["futurePrivate"] = Extra()
                };
                var value = new JsonObject { ["entries"] = new JsonArray(row), ["selected"] = null, ["futurePrivate"] = Extra() };
                if (!legacy) value["schemaVersion"] = 1;
                Write(path, value);
                using var model = new LocalModel(home);
                bool AllPreserved(JsonObject saved) => Preserved(saved["futurePrivate"]) && Preserved(saved["entries"]![0]!["futurePrivate"]) &&
                    Preserved(saved["entries"]![0]!["models"]![0]!["futurePrivate"]) && Preserved(saved["entries"]![0]!["models"]![0]!["cost"]!["futurePrivate"]);
                bool PrivateView() => JsonSerializer.Serialize(model.SwitchState(), Json).Contains("futurePrivate", StringComparison.Ordinal);
                Probe(!PrivateView(), "provider API hides unknown shelf, provider and model metadata before a write");
                model.SelectSwitch("pi:fixture");
                var selected = Read(path);
                Probe(AllPreserved(selected) && selected["selected"]?.GetValue<string>() == "pi:fixture" && selected["schemaVersion"]?.GetValue<int>() == 1,
                    (legacy ? "legacy" : "schema-1") + " CC Switch selection preserves all private disk extensions");
                // Put the original fixture back to exercise import independently
                // even when the selection regression fails on the old code.
                value["selected"] = "pi:fixture"; Write(path, value);
                await model.ImportSwitchAsync(CancellationToken.None);
                var imported = Read(path);
                Probe(AllPreserved(imported) && imported["selected"]?.GetValue<string>() == "pi:fixture" &&
                      imported["entries"]![0]!["name"]?.GetValue<string>() == "Imported fixture" &&
                      imported["entries"]![0]!["models"]![0]!["maxTokens"]?.GetValue<int>() == 8192 &&
                      imported["entries"]![0]!["models"]![0]!["cost"]!["input"]?.GetValue<int>() == 2,
                    "real CC Switch reimport refreshes known fields while retaining same-provider and same-model extensions");
                Probe(!PrivateView(), "provider API hides retained private extensions after import");
                var once = File.ReadAllBytes(path);
                await model.ImportSwitchAsync(CancellationToken.None);
                Probe(once.SequenceEqual(File.ReadAllBytes(path)), "CC Switch reimport is byte-stable with extension data");
                Probe(!File.ReadAllText(path).Contains("synthetic-import-fixture", StringComparison.Ordinal), "CC Switch saves no credential from its fixture database");
                using var restarted = new LocalModel(home);
                restarted.SelectSwitch("pi:fixture");
                Probe(AllPreserved(Read(path)), "CC Switch extensions survive a new model instance and selection");
                foreach (var version in new[] { "2", "0", "null", "\"1\"" })
                {
                    var future = value.DeepClone().AsObject(); future["schemaVersion"] = JsonNode.Parse(version); Write(path, future);
                    var before = File.ReadAllBytes(path); var selectRefused = false; var importRefused = false;
                    try { model.SelectSwitch("pi:fixture"); }
                    catch (Exception e) when (e is IOException or InvalidDataException or JsonException) { selectRefused = true; }
                    Probe(selectRefused && before.SequenceEqual(File.ReadAllBytes(path)), "CC Switch selection refuses unsupported schemas without rewriting them");
                    Write(path, future);
                    try { await model.ImportSwitchAsync(CancellationToken.None); }
                    catch (Exception e) when (e is IOException or InvalidDataException or JsonException) { importRefused = true; }
                    Probe(importRefused && before.SequenceEqual(File.ReadAllBytes(path)), "CC Switch reimport refuses unsupported schemas without rewriting them");
                }
            }
        }
        finally
        {
            Environment.SetEnvironmentVariable("Q_PET_SUITE_ROOT", previousSuite);
            Environment.SetEnvironmentVariable("Q_PET_CC_SWITCH_DB", previousDb);
        }
        check(failures.Count == 0, "CC Switch persistence regressions: " + (failures.Count == 0 ? "all passed" : string.Join(" | ", failures)));
    }
}
