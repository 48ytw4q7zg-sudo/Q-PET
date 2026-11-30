using System.Security.Cryptography;
using System.Text.Json;
using System.Text.Json.Nodes;
using QPet;
using QPet.Core;
using QPet.Social;

// Use the production loaders, saves and suite-startup binding. Arbitrary-file
// copy tests alone cannot detect a typed serializer discarding future fields.
internal static class SettingsPreservationChecks
{
    private static readonly JsonSerializerOptions Json = new(JsonSerializerDefaults.Web);
    private static JsonObject Read(string file) => JsonNode.Parse(File.ReadAllBytes(file))!.AsObject();
    private static void Write(string file, JsonObject value)
    {
        Directory.CreateDirectory(Path.GetDirectoryName(file)!);
        File.WriteAllText(file, value.ToJsonString());
    }
    private static JsonNode Extension() => JsonNode.Parse("""{"privatePreference":"future-only-value","nested":[null,true,17,{"字体":"蓝鲸"}]}""")!;
    private static bool Equal(JsonNode? expected, JsonNode? actual) => JsonNode.DeepEquals(expected, actual);
    private static bool Refused(Action action)
    {
        try { action(); return false; }
        catch (Exception e) when (e is IOException or InvalidDataException or JsonException or ArgumentException) { return true; }
    }

    internal static async Task RunAsync(string root, Action<bool, string> check)
    {
        var failures = new List<string>();
        void Probe(bool passed, string note)
        {
            if (passed) check(true, note);
            else { failures.Add(note); Console.WriteLine("FAIL " + note); }
        }
        var directory = Path.Combine(root, "settings-preservation");
        var at = new DateTimeOffset(2026, 11, 30, 12, 0, 0, TimeSpan.Zero);

        foreach (var legacy in new[] { true, false })
        {
            var home = Path.Combine(directory, "pet-" + legacy);
            var file = Path.Combine(home, "pet-state.json");
            var original = JsonSerializer.SerializeToNode(new PetData(new PetSettings { WatchCodex = false, VoiceEnabled = true, Volume = 47 },
                new PetGrowth { Diary = [new(at.AddDays(-1), CareAction.Feed, 3)] }), Json)!.AsObject();
            if (legacy) original.Remove("schemaVersion"); else original["schemaVersion"] = 1;
            original["futureProfile"] = Extension();
            original["settings"]!["futureVoice"] = Extension();
            original["growth"]!["futureGrowth"] = Extension();
            original["growth"]!["diary"]![0]!["futureEntry"] = Extension();
            Write(file, original);
            var bytes = File.ReadAllBytes(file);
            var store = new PetStore(home);
            var loaded = store.Load();
            Probe(File.ReadAllBytes(file).SequenceEqual(bytes), "loading a supported pet profile never rewrites it");
            store.Save(loaded with { Settings = loaded.Settings with { Theme = "light" }, Growth = loaded.Growth.Apply(CareAction.Pat, at).Growth });
            var saved = Read(file);
            Probe(saved["schemaVersion"]?.ToJsonString() == "1" &&
                  Equal(original["futureProfile"], saved["futureProfile"]) &&
                  Equal(original["settings"]!["futureVoice"], saved["settings"]!["futureVoice"]) &&
                  Equal(original["growth"]!["futureGrowth"], saved["growth"]!["futureGrowth"]) &&
                  Equal(original["growth"]!["diary"]![0]!["futureEntry"], saved["growth"]!["diary"]![1]!["futureEntry"]),
                (legacy ? "legacy" : "schema-1") + " pet settings and diary extensions survive actual care/settings saves");
            var restored = new PetStore(home).Load();
            Probe(restored.Settings.Theme == "light" && restored.Settings.VoiceEnabled && restored.Settings.Volume == 47 && restored.Growth.Pats == 1,
                "pet persistence retains known personal choices and the requested care change");
        }

        {
            var home = Path.Combine(directory, "public-pet-state"); var file = Path.Combine(home, "pet-state.json");
            var original = JsonSerializer.SerializeToNode(new PetData(new PetSettings { WatchCodex = false },
                new PetGrowth { Diary = [new(at.AddDays(-1), CareAction.Feed, 3)] }), Json)!.AsObject();
            original["futureProfile"] = Extension(); original["settings"]!["futureVoice"] = Extension();
            original["growth"]!["futureGrowth"] = Extension(); original["growth"]!["diary"]![0]!["futureEntry"] = Extension();
            Write(file, original);
            var oldSuite = Environment.GetEnvironmentVariable("Q_PET_SUITE_ROOT");
            var oldData = Environment.GetEnvironmentVariable("Q_PET_DATA_DIR");
            Environment.SetEnvironmentVariable("Q_PET_SUITE_ROOT", Path.Combine(home, "uninstalled-suite"));
            Environment.SetEnvironmentVariable("Q_PET_DATA_DIR", home);
            try
            {
                // These are the actual /api/state, /api/settings and /api/action
                // response objects, including their growth/diary projections.
                await using var service = new PanelService(home, Path.Combine(home, "sessions"), new ModelLibrary(home, AppContext.BaseDirectory));
                var responses = new[] {
                    await service.ReadAsync(CancellationToken.None),
                    await service.ConfigureAsync(JsonSerializer.SerializeToElement(new { theme = "light" }), CancellationToken.None),
                    await service.ActAsync("pat", CancellationToken.None),
                };
                Probe(responses.All(value => !JsonSerializer.Serialize(value, Json).Contains("future", StringComparison.Ordinal)),
                    "actual pet state, settings and care responses never serialize opaque profile, voice, growth or diary extensions");
                var saved = Read(file);
                Probe(Equal(original["futureProfile"], saved["futureProfile"]) &&
                      Equal(original["settings"]!["futureVoice"], saved["settings"]!["futureVoice"]) &&
                      Equal(original["growth"]!["futureGrowth"], saved["growth"]!["futureGrowth"]) &&
                      Equal(original["growth"]!["diary"]![0]!["futureEntry"], saved["growth"]!["diary"]![1]!["futureEntry"]),
                    "actual pet API mutations retain private extensions only on disk");
                var before = File.ReadAllBytes(file); var rejected = false;
                try { await service.ConfigureAsync(JsonSerializer.SerializeToElement(new { futureVoice = "replace" }), CancellationToken.None); }
                catch (ArgumentException) { rejected = true; }
                Probe(rejected && File.ReadAllBytes(file).SequenceEqual(before),
                    "pet settings API cannot edit an opaque stored extension");
            }
            finally
            {
                Environment.SetEnvironmentVariable("Q_PET_SUITE_ROOT", oldSuite);
                Environment.SetEnvironmentVariable("Q_PET_DATA_DIR", oldData);
            }
        }

        foreach (var version in new[] { "2", "0", "null", "\"1\"" })
        {
            var home = Path.Combine(directory, "pet-reject-" + Guid.NewGuid().ToString("N"));
            var file = Path.Combine(home, "pet-state.json");
            var value = JsonSerializer.SerializeToNode(PetData.Default, Json)!.AsObject();
            value["schemaVersion"] = JsonNode.Parse(version); value["futureProfile"] = Extension(); Write(file, value);
            var bytes = File.ReadAllBytes(file); var store = new PetStore(home); var loaded = store.Load();
            Probe(store.LoadNotice is not null && Refused(() => store.Save(loaded)) && File.ReadAllBytes(file).SequenceEqual(bytes),
                "unsupported pet schema " + version + " remains byte-for-byte unchanged");
            Probe(Refused(() => new PetStore(home).Save(PetData.Default)) && File.ReadAllBytes(file).SequenceEqual(bytes),
                "a direct pet save cannot bypass the persisted schema guard");
        }
        {
            var home = Path.Combine(directory, "pet-replaced"); var store = new PetStore(home);
            store.Save(PetData.Default); var loaded = store.Load(); var file = Path.Combine(home, "pet-state.json");
            var value = Read(file); value["schemaVersion"] = 2; Write(file, value); var bytes = File.ReadAllBytes(file);
            Probe(Refused(() => store.Save(loaded)) && File.ReadAllBytes(file).SequenceEqual(bytes),
                "a cached pet profile cannot overwrite a subsequently installed future schema");
        }

        var suite = Path.Combine(directory, "suite");
        Write(Path.Combine(suite, "state", "install.json"), new() { ["schemaVersion"] = 1, ["sourceMode"] = "Vendor" });
        Write(Path.Combine(suite, "config", "suite.json"), JsonNode.Parse("""
            {"schemaVersion":1,"qq":{"enabled":false,"ownerQQ":"","qpetGroups":[]},
             "model":{"enabled":false,"id":"","maxTokens":4096,"agentBackend":"proxy"},
             "ports":{"onebot":6700},"cooperation":{"enabled":false}}
            """)!.AsObject());
        var previous = Environment.GetEnvironmentVariable("Q_PET_SUITE_ROOT");
        Environment.SetEnvironmentVariable("Q_PET_SUITE_ROOT", suite);
        try
        {
            foreach (var legacy in new[] { true, false })
            {
                var home = Path.Combine(directory, "social-" + legacy); var file = Path.Combine(home, "social", "settings.json");
                var original = JsonSerializer.SerializeToNode(new SocialSettings { IdleMinutes = 23, QqGroupCooldownSeconds = 123 }, Json)!.AsObject();
                if (legacy) original.Remove("schemaVersion"); else original["schemaVersion"] = 1;
                original["futurePrivate"] = Extension(); Write(file, original);
                await using var social = new SocialEngine(home);
                var startup = Read(file);
                Probe(startup["schemaVersion"]?.ToJsonString() == "1" && Equal(startup["futurePrivate"], original["futurePrivate"]),
                    (legacy ? "legacy" : "schema-1") + " social extensions survive real suite binding during startup");
                social.Configure(JsonSerializer.SerializeToElement(new { idleMinutes = 31, qqGroupMode = "quiet" }, Json));
                var saved = Read(file);
                Probe(Equal(saved["futurePrivate"], original["futurePrivate"]) && social.Settings.IdleMinutes == 31 && social.Settings.QqGroupCooldownSeconds == 123,
                    "real social settings save preserves private extensions and unrelated known preferences");
                var state = JsonSerializer.Serialize(social.State(), Json);
                Probe(!state.Contains("futurePrivate", StringComparison.Ordinal) && !state.Contains("future-only-value", StringComparison.Ordinal),
                    "social API state excludes opaque private extensions");
                foreach (var patch in new[] { "{\"futurePrivate\":null}", "{\"unrecognized\":true}", "{\"schemaVersion\":2}", "{\"modelEnabled\":true}" })
                {
                    var before = File.ReadAllBytes(file);
                    using var document = JsonDocument.Parse(patch);
                    Probe(Refused(() => social.Configure(document.RootElement)) && File.ReadAllBytes(file).SequenceEqual(before),
                        "social API rejects extension, unknown, schema-changing or suite-owned patches without rewriting settings");
                }
                var replacement = Read(file); replacement["schemaVersion"] = 2; Write(file, replacement); var replaced = File.ReadAllBytes(file);
                Probe(Refused(() => social.Configure(JsonSerializer.SerializeToElement(new { idleMinutes = 32 }))) && File.ReadAllBytes(file).SequenceEqual(replaced),
                    "a running social engine cannot overwrite a newer persisted schema");
            }
            foreach (var version in new[] { "2", "0", "null", "\"1\"" })
            {
                var home = Path.Combine(directory, "social-reject-" + Guid.NewGuid().ToString("N")); var file = Path.Combine(home, "social", "settings.json");
                var value = JsonSerializer.SerializeToNode(new SocialSettings(), Json)!.AsObject();
                value["schemaVersion"] = JsonNode.Parse(version); value["futurePrivate"] = Extension(); Write(file, value); var bytes = File.ReadAllBytes(file);
                var refused = false;
                try { await using var social = new SocialEngine(home); }
                catch (Exception e) when (e is IOException or InvalidDataException or JsonException or ArgumentException) { refused = true; }
                Probe(refused && File.ReadAllBytes(file).SequenceEqual(bytes),
                    "unsupported social schema " + version + " blocks startup binding without rewriting the original");
            }
        }
        finally { Environment.SetEnvironmentVariable("Q_PET_SUITE_ROOT", previous); }

        foreach (var legacy in new[] { true, false })
        {
            var home = Path.Combine(directory, "model-" + legacy); Directory.CreateDirectory(home);
            var core = Path.Combine(home, "live2dcubismcore.min.js"); File.WriteAllText(core, "// local resource validation fixture");
            var model = Path.Combine(home, "custom.model3.json");
            File.WriteAllText(model, """{"Version":3,"FileReferences":{"Moc":"custom.moc3","Textures":["texture.png"]}}""");
            File.WriteAllBytes(Path.Combine(home, "custom.moc3"), "MOC3fixture"u8.ToArray());
            File.WriteAllBytes(Path.Combine(home, "texture.png"), [1]);
            var original = new JsonObject { ["Core"] = core, ["Hash"] = Convert.ToHexString(SHA256.HashData(File.ReadAllBytes(core))),
                ["Model"] = model, ["futureModel"] = Extension() };
            if (!legacy) original["schemaVersion"] = 1;
            var file = Path.Combine(home, "runtime.json"); Write(file, original);
            var library = new ModelLibrary(home, home); library.Select("--use-model", model);
            var saved = Read(file);
            Probe(saved["schemaVersion"]?.ToJsonString() == "1" && Equal(original["futureModel"], saved["futureModel"]) && saved["Model"]?.GetValue<string>() == model,
                "custom Live2D selection preserves existing extensions and adds only the supported schema marker");
            saved["schemaVersion"] = 2; Write(file, saved); var bytes = File.ReadAllBytes(file);
            Probe(Refused(() => library.Select("--use-model", model)) && File.ReadAllBytes(file).SequenceEqual(bytes),
                "custom Live2D selection never overwrites a future runtime schema");
        }

        foreach (var legacy in new[] { true, false })
        {
            var home = Path.Combine(directory, "memory-" + legacy); var memory = new CompanionMemory(home);
            memory.Record("owner", "original", "owner", "我想了解蓝鲸记忆", false, at, true);
            var file = Directory.GetFiles(Path.Combine(home, "memory", "active"), "*.json").Single(); var original = Read(file);
            if (legacy) original.Remove("schemaVersion"); else original["schemaVersion"] = 1;
            original["futureMemory"] = Extension();
            foreach (var field in new[] { "Notes", "Recent", "Intents" }) original[field]![0]!["futureEntry"] = Extension();
            Write(file, original);
            memory.SetCue("owner", "继续聊蓝鲸", at);
            var saved = Read(file);
            Probe(saved["schemaVersion"]?.ToJsonString() == "1" && Equal(original["futureMemory"], saved["futureMemory"]) &&
                  new[] { "Notes", "Recent", "Intents" }.All(field => Equal(original[field]![0]!["futureEntry"], saved[field]![0]!["futureEntry"])),
                "active memory saves preserve nested note, line and intent extensions");
            Probe(!JsonSerializer.Serialize(memory.Snapshot("owner", at)).Contains("future-only-value", StringComparison.Ordinal),
                "opaque stored memory extensions never enter the model-facing memory snapshot");
            saved["schemaVersion"] = 2; Write(file, saved); var bytes = File.ReadAllBytes(file);
            Probe(Refused(() => memory.SetCue("owner", "不得覆盖", at)) && File.ReadAllBytes(file).SequenceEqual(bytes),
                "an unsupported active memory schema is left unchanged");
            Probe(Refused(() => memory.Record("owner", "future-event", "owner", "我想了解新话题", false, at, true)) &&
                  !memory.HasEvent("owner", "future-event") && File.ReadAllBytes(file).SequenceEqual(bytes),
                "an unsupported memory schema cannot archive an event before rejecting its active-card update");
        }
        check(failures.Count == 0, "settings preservation regression set: " + (failures.Count == 0 ? "all passed" : string.Join(" | ", failures)));
    }
}
