using System.Diagnostics;
using System.Reflection;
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
    private static Task<T> Cli<T>(LocalModel model, string mode, object input) =>
        (Task<T>)typeof(LocalModel).GetMethod("Cli", BindingFlags.Instance | BindingFlags.NonPublic)!
            .MakeGenericMethod(typeof(T)).Invoke(model, [mode, input, CancellationToken.None])!;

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
            File.CreateSymbolicLink(alias, python); python = alias;
        }
        var suite = Path.Combine(directory, "suite");
        Write(Path.Combine(suite, "state", "install.json"), new()
        {
            ["schemaVersion"] = 1, ["paths"] = new JsonObject { ["python"] = Path.GetFullPath(python) }
        });
        var db = Path.GetFullPath(Path.Combine(directory, "cc-switch.db"));
        var setup = new ProcessStartInfo(python) { UseShellExecute = false, RedirectStandardOutput = true, RedirectStandardError = true };
        foreach (var arg in new[] { "-I", "-B", "-c", """
            import json, sqlite3, sys
            c = sqlite3.connect(sys.argv[1])
            c.execute('CREATE TABLE providers(id TEXT, app_type TEXT, name TEXT, settings_config TEXT)')
            config = {'baseUrl':'http://127.0.0.1:8317/v1','api':'openai-completions',
                      'apiKey':'synthetic-import-fixture','models':[{'id':'fixture-model','maxTokens':8192,'cost':{'input':2}},
                                                                  {'id':'new-model','maxTokens':2048}]}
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
            using (var reader = new LocalModel(Path.Combine(directory, "process-protocol")))
            {
                // The actual list command never reads stdin. More than one pipe
                // buffer makes a mistaken write fail deterministically when the
                // otherwise successful importer exits, instead of relying on timing.
                var unused = new { fixture = new string('x', 1024 * 1024) };
                var rows = await Cli<LocalModel.SwitchRow[]>(reader, "list", unused);
                Probe(rows is [{ Name: "Imported fixture" }],
                    "CC Switch list completes without writing unused stdin after the real importer exits");
                var auth = await Cli<JsonElement>(reader, "resolve", new { app = rows[0].App, id = rows[0].Id,
                    fingerprint = rows[0].Fingerprint, baseUrl = rows[0].BaseUrl, api = rows[0].Api });
                Probe(auth.GetProperty("key").GetString() == "synthetic-import-fixture",
                    "CC Switch resolve still consumes its complete JSON request through stdin");
                var refused = false;
                try { await Cli<JsonElement>(reader, "fixture-private-stderr", unused); }
                catch (InvalidDataException error)
                {
                    refused = error.Message == "此接口配置已变化或授权不可用，请重新导入。";
                }
                Probe(refused, "an importer that exits before reading stdin returns a fixed error without exposing stderr");
            }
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
                var originalPublic = JsonSerializer.Serialize(model.SwitchState(), Json);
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
                var newModel = (imported["entries"]?[0]?["models"] as JsonArray)?.OfType<JsonObject>()
                    .SingleOrDefault(item => item["id"]?.GetValue<string>() == "new-model");
                Probe(newModel is not null && newModel["futurePrivate"] is null && newModel["cost"]?["futurePrivate"] is null,
                    "CC Switch private extensions are not inherited by a different newly imported model");
                var publicText = JsonSerializer.Serialize(model.SwitchState(), Json);
                var publicModel = JsonNode.Parse(publicText)?["entries"]?[0]?["models"]?[0];
                Probe(publicModel?["id"]?.GetValue<string>() == "fixture-model" &&
                      publicModel?["maxTokens"]?.GetValue<int>() == 8192 && publicModel?["cost"]?["input"]?.GetValue<int>() == 2,
                    "CC Switch public projection preserves known imported model metadata");
                Probe(!originalPublic.Contains("switch-extension-fixture", StringComparison.Ordinal) &&
                      !publicText.Contains("switch-extension-fixture", StringComparison.Ordinal),
                    "CC Switch public state hides the private extension value before and after import");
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
