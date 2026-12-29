using System.Collections.Concurrent;
using System.Net;
using System.Text.Json;
using System.Text.Json.Nodes;
using Microsoft.AspNetCore.Builder;
using Microsoft.AspNetCore.Hosting;
using Microsoft.AspNetCore.Hosting.Server;
using Microsoft.AspNetCore.Hosting.Server.Features;
using Microsoft.AspNetCore.Http;
using Microsoft.Extensions.DependencyInjection;
using Microsoft.Extensions.Logging;
using QPet;
using QPet.Social;

internal static class SuiteChecks
{
    internal static async Task RunAsync(string root, Action<bool, string> check)
    {
        var json = new JsonSerializerOptions(JsonSerializerDefaults.Web);
        var fixture = JsonNode.Parse("""
            {"schemaVersion":1,"qq":{"enabled":false,"botQQ":"12345","ownerQQ":"67890",
             "qpetGroups":["123456"],"astrbotGroups":[],"maibotGroups":[],"qqPath":""},
             "model":{"enabled":true,"baseUrl":"http://127.0.0.1:8317/v1","id":"cn/hy4flash-free",
             "maxTokens":4096,"apiKey":"private-model-key-fixture"},
             "cooperation":{"astrbotApiKey":"private-astrbot-key-fixture","bridgeToken":"private-bridge-token-fixture","astrbotConfigId":"default"},
             "capabilities":{"vision":{"mode":"native","modelId":"","apiKey":"private-optional-key-fixture"},
             "tts":{"mode":"shared","modelId":"vendor/tts","voice":"coral","futureSecret":"private-tts-secret-fixture"},"urlReaderEnabled":true},
             "persona":{"mode":"native","name":"小鲸","prompt":"分享学习心得","voice":"简洁","futureSecret":"private-persona-secret-fixture"},
             "ports":{"llbotWeb":3080,"onebot":6700,"astrbotWeb":6185,"astrbotWs":6199,"maibotWeb":8001},
             "onebotToken":"private-onebot-token-fixture","upstream":{"password":"private-extra-field-fixture"}}
            """)!.AsObject();
        var exposed = JsonSerializer.Serialize(CompanionSuite.PublicConfiguration(fixture), json);
        check(!exposed.Contains("private-") && exposed.Contains("\"apiKeyConfigured\":true") &&
            exposed.Contains("\"onebotTokenConfigured\":true") && !exposed.Contains("upstream"),
            "suite state uses an allowlist and never returns model keys, OneBot tokens or future private fields");
        check(exposed.Contains("vendor/tts") && exposed.Contains("coral") && exposed.Contains("astrbotConfigId") &&
            !exposed.Contains("futureSecret") && !exposed.Contains("private-optional-key-fixture"),
            "optional role/persona state exposes only explicit public fields, not nested future credentials");
        using (var empty = JsonDocument.Parse(JsonSerializer.Serialize(CompanionSuite.PublicConfiguration(null), json)))
            check(!empty.RootElement.GetProperty("qq").GetProperty("enabled").GetBoolean() &&
                !empty.RootElement.GetProperty("model").GetProperty("enabled").GetBoolean(),
                "missing suite configuration starts with QQ and live models disabled");

        check(CompanionSuite.Command("start", "maibot").Script == "Start-QPetSuite.ps1" &&
            CompanionSuite.Command("startup-off", "All").Arguments.Contains("-Json"),
            "suite actions resolve to fixed installed scripts with structured arguments");
        foreach (var pair in new[] { ("start; whoami", "All"), ("start", "../llbot"), ("start", "All -Root C:\\"), ("startup-on", "llbot") })
        {
            var refused = false;
            try { CompanionSuite.Command(pair.Item1, pair.Item2); } catch (ArgumentException) { refused = true; }
            check(refused, "suite refuses unsupported or command-bearing lifecycle arguments");
        }
        var invalidRoot = false;
        try { CompanionSuite.AbsoluteDirectory("relative/suite"); } catch (InvalidDataException) { invalidRoot = true; }
        check(invalidRoot, "suite refuses a relative runtime directory");
        using (var secretId = JsonDocument.Parse("""{"model":{"enabled":true,"id":"sk-fixture-model-id-must-be-rejected"}}"""))
        {
            var refused = false;
            try { CompanionSuite.ValidateModelSelection(secretId.RootElement, fixture); } catch (ArgumentException) { refused = true; }
            check(refused, "a credential-shaped model ID is refused before stopping any suite component");
        }

        var directory = Directory.CreateDirectory(Path.Combine(root, "unified-suite")).FullName;
        var previousSuiteRoot = Environment.GetEnvironmentVariable("Q_PET_SUITE_ROOT");
        try
        {
            var managed = Path.Combine(directory, "runtime-fixture");
            Environment.SetEnvironmentVariable("Q_PET_SUITE_ROOT", managed);
            Directory.CreateDirectory(Path.Combine(managed, "state"));
            var python = Path.Combine(managed, "python.exe");
            File.WriteAllBytes(python, []); // Resolution only: this fixture is never executed.
            File.WriteAllText(Path.Combine(managed, "state", "install.json"),
                JsonSerializer.Serialize(new { root = managed, paths = new { python } }));
            check(new CompanionSuite(directory).PythonExecutable() == python,
                "CC Switch can resolve the managed Python without relying on the user's PATH");
            File.WriteAllText(Path.Combine(managed, "state", "install.json"),
                JsonSerializer.Serialize(new { root = Path.Combine(directory, "former-install"), paths = new { python } }));
            var moved = new CompanionSuite(directory);
            check(moved.RelocationRequired && moved.PythonExecutable() is null,
                "a copied suite cannot execute a stale Python path even while that executable still exists");
            var refusedMovedModel = false;
            try { moved.ModelSettings(JsonSerializer.SerializeToElement(new { model = new { } })); }
            catch (ArgumentException) { refusedMovedModel = true; }
            check(refusedMovedModel, "a moved suite must be repaired before model diagnostics can launch an agent");
            File.WriteAllText(Path.Combine(managed, "state", "install.json"),
                JsonSerializer.Serialize(new { root = managed, paths = new { python } }));
            File.WriteAllText(Path.Combine(managed, "state", "relocation-pending.json"), "{}");
            check(moved.RelocationRequired && moved.PythonExecutable() is null,
                "an interrupted relocation remains blocked after installation metadata has been rewritten");
            File.Delete(Path.Combine(managed, "state", "relocation-pending.json"));
            check(!moved.RelocationRequired && moved.PythonExecutable() == python,
                "completed relocation restores current-directory Python discovery");
        }
        finally { Environment.SetEnvironmentVariable("Q_PET_SUITE_ROOT", previousSuiteRoot); }
        var configFile = Path.Combine(directory, "suite.json");
        var calls = new ConcurrentQueue<(string Model, string Auth)>();
        var prompts = new ConcurrentQueue<string>();
        var profileAuth = new ConcurrentQueue<string>();
        var profileMode = "valid";
        var builder = WebApplication.CreateSlimBuilder(new WebApplicationOptions { Args = [] });
        builder.Logging.ClearProviders();
        builder.WebHost.ConfigureKestrel(o => o.Listen(IPAddress.Loopback, 0));
        await using var server = builder.Build();
        server.MapPost("/v1/chat/completions", async context =>
        {
            using var request = await JsonDocument.ParseAsync(context.Request.Body);
            var id = request.RootElement.GetProperty("model").GetString()!;
            calls.Enqueue((id, context.Request.Headers.Authorization.ToString()));
            prompts.Enqueue(request.RootElement.GetProperty("messages")[0].GetProperty("content").GetString()!);
            await context.Response.WriteAsJsonAsync(new
            {
                model = id,
                choices = new[] { new { finish_reason = "stop", message = new { role = "assistant",
                    content = """{"watch":true,"lines":[{"text":"统一模型已连接"}],"endRound":true,"gesture":"inspect"}""" } } },
                usage = new { prompt_tokens = 11, completion_tokens = 7 }
            });
        });
        server.MapGet("/v1/models", () => Results.Json(new { data = new[] { new { id = "cn/hy4flash-free" } } }));
        server.MapGet("/redirect/models", () => Results.Redirect("/v1/models"));
        server.MapGet("/invalid/models", () => Results.Json(new[] { "unexpected-array" }));
        server.MapGet("/api/v1/chat/configs", (HttpContext context) =>
        {
            profileAuth.Enqueue(context.Request.Headers.Authorization.ToString());
            return profileMode switch
            {
                "redirect" => Results.Redirect("/v1/models"),
                "invalid" => Results.Json(new { status = "ok", data = new { info_list = "private-invalid-shape" } }),
                "denied" => Results.Json(new { message = "private-error-body-fixture" }, statusCode: 403),
                _ => Results.Json(new { status = "ok", data = new { info_list = new[] {
                    new { id = "default", name = "default", path = "/private/path/config.json", apiKey = "private-native-key-fixture" },
                    new { id = "native-profile", name = "学习助手", path = "/private/native/config.json", apiKey = "private-other-key-fixture" },
                    new { id = "other-profile", name = "private-astrbot-key-fixture", path = "/private/config.json", apiKey = "private-extra-key-fixture" },
                } } })
            };
        });
        await server.StartAsync();
        try
        {
            var address = server.Services.GetRequiredService<IServer>().Features.Get<IServerAddressesFeature>()!.Addresses.Single();
            fixture["model"]!["baseUrl"] = address + "/v1";
            File.WriteAllText(configFile, fixture.ToJsonString());
            using var model = new LocalModel(directory);
            var catalog = model.BindSuite(configFile);
            var binding = File.ReadAllText(Path.Combine(directory, "model-provider.json"));
            check(catalog.Models.SequenceEqual(new[] { "cn/hy4flash-free" }) &&
                !binding.Contains("private-model-key-fixture") && binding.Contains("qpet-suite"),
                "suite binding preserves the full model ID and stores a credential reference instead of a key copy");
            var input = new Incoming("owner", "suite-fixture", "fixture-speaker", "测试统一模型", true, true, false, false, null, DateTimeOffset.UtcNow);
            var memory = new MemorySnapshot([], [], null, [], null);
            using var deadline = new CancellationTokenSource(TimeSpan.FromSeconds(20));
            var result = await model.DecideAsync(input, memory, "cn/hy4flash-free", 4096, deadline.Token, backend: "proxy");
            check(result.Plan is { Route: "model" } && calls.TryDequeue(out var first) &&
                first.Model == "cn/hy4flash-free" && first.Auth == "Bearer private-model-key-fixture",
                "suite model makes a real loopback request with the configured full model ID and credential");
            check(prompts.TryDequeue(out var nativePrompt) && nativePrompt.Contains("蓝发鲸尾") && !nativePrompt.Contains("分享学习心得"),
                "native persona ownership preserves Q-PET's existing identity during real model calls");
            fixture["persona"]!["mode"] = "shared";
            File.WriteAllText(configFile, fixture.ToJsonString());
            await model.DecideAsync(input, memory, "cn/hy4flash-free", 4096, deadline.Token, backend: "proxy");
            check(calls.TryDequeue(out _) && prompts.TryDequeue(out var sharedPrompt) && sharedPrompt.Contains("你是 小鲸") &&
                sharedPrompt.Contains("分享学习心得") && sharedPrompt.Contains("表达风格：简洁") &&
                sharedPrompt.Contains("只输出 JSON") && !sharedPrompt.Contains("蓝发鲸尾"),
                "the selected suite persona reaches Q-PET's actual request while preserving response/scope constraints");
            fixture["persona"]!["mode"] = "native";
            fixture["model"]!["apiKey"] = "rotated-suite-key-fixture";
            File.WriteAllText(configFile, fixture.ToJsonString());
            await model.DecideAsync(input, memory, "cn/hy4flash-free", 4096, deadline.Token, backend: "proxy");
            check(calls.TryDequeue(out var rotated) && rotated.Auth == "Bearer rotated-suite-key-fixture",
                "suite credential rotation is read at request time without rewriting the binding");
            fixture["model"]!["apiKey"] = "";
            fixture["model"]!["allowEmptyApiKey"] = true;
            File.WriteAllText(configFile, fixture.ToJsonString());
            var discovered = await model.RefreshDirectoryAsync(deadline.Token);
            await model.DecideAsync(input, memory, "cn/hy4flash-free", 4096, deadline.Token, backend: "proxy");
            check(discovered.Count == 1 && calls.TryDequeue(out var anonymous) && anonymous.Auth.Length == 0,
                "an explicitly unauthenticated local service supports both model listing and chat without an empty Bearer header");

            fixture["model"]!["id"] = "cn/different-model";
            File.WriteAllText(configFile, fixture.ToJsonString());
            var drift = await model.DecideAsync(input, memory, "cn/hy4flash-free", 4096, deadline.Token, backend: "proxy");
            check(drift.Plan is null && calls.IsEmpty,
                "model identity drift cannot send a request until the suite binding is reapplied");
            fixture["model"]!["baseUrl"] = "https://example.com/v1";
            File.WriteAllText(configFile, fixture.ToJsonString());
            var rejected = false;
            try { LocalModel.SuiteModel(configFile); } catch (InvalidDataException) { rejected = true; }
            check(rejected, "remote suite model endpoints cannot inherit the loopback empty-key exemption");
            fixture["model"]!["apiKey"] = "remote-model-key-fixture";
            fixture["model"]!["baseUrl"] = "https://example.com/openai/v1";
            File.WriteAllText(configFile, fixture.ToJsonString());
            check(LocalModel.SuiteModel(configFile).BaseUrl == "https://example.com/openai/v1" &&
                !LocalModel.SuiteUri("http://example.com/v1", out _) &&
                !LocalModel.SuiteUri("https://user:secret@example.com/v1", out _) &&
                !LocalModel.SuiteUri("https://example.com/v1?key=secret", out _),
                "explicit suite HTTPS supports provider-specific roots while refusing remote cleartext and URL credentials");

            var modelSuite = Path.Combine(directory, "api-onboarding");
            Directory.CreateDirectory(Path.Combine(modelSuite, "config"));
            fixture["model"]!["baseUrl"] = address + "/v1";
            fixture["model"]!["id"] = "cn/hy4flash-free";
            fixture["model"]!["apiKey"] = "private-model-key-fixture";
            fixture["model"]!["agentBackend"] = "proxy";
            fixture["ports"]!["astrbotWeb"] = new Uri(address).Port;
            File.WriteAllText(Path.Combine(modelSuite, "config", "suite.json"), fixture.ToJsonString());
            Environment.SetEnvironmentVariable("Q_PET_SUITE_ROOT", modelSuite);
            try
            {
                var manager = new CompanionSuite(directory);
                var profiles = JsonSerializer.SerializeToElement(await manager.AstrBotConfigurationsAsync(deadline.Token), json);
                check(profiles.GetProperty("profiles").GetArrayLength() == 3 &&
                    profiles.GetProperty("profiles")[1].GetProperty("name").GetString() == "学习助手" &&
                    !profiles.GetRawText().Contains("private-") && profileAuth.TryDequeue(out var profileKey) && profileKey == "Bearer private-astrbot-key-fixture",
                    "profile selection reads the real chat-scoped endpoint with private auth and returns only sanitized ids/names");
                foreach (var invalidProfiles in new[] { "redirect", "invalid", "denied" })
                {
                    profileMode = invalidProfiles;
                    var refused = false;
                    try { await manager.AstrBotConfigurationsAsync(deadline.Token); }
                    catch (SuiteOperationException error) { refused = !error.Message.Contains("private-"); }
                    check(refused, "native profile diagnostics reject redirects and malformed/auth failures without echoing private response bodies");
                }
                profileMode = "valid";
                var emptyPatch = JsonSerializer.SerializeToElement(new { model = new { apiKey = "" } }, json);
                var discoveredModel = JsonSerializer.SerializeToElement(await manager.GetModelsAsync(emptyPatch, deadline.Token), json);
                check(discoveredModel.GetProperty("models")[0].GetString() == "cn/hy4flash-free" &&
                    !discoveredModel.GetRawText().Contains("private-model-key-fixture"),
                    "unified onboarding discovers actual API models without saving or echoing the credential");
                var testedModel = JsonSerializer.SerializeToElement(await manager.TestModelAsync(emptyPatch, deadline.Token), json);
                check(testedModel.GetProperty("ok").GetBoolean() && testedModel.GetProperty("model").GetString() == "cn/hy4flash-free" &&
                    calls.TryDequeue(out var tested) && tested.Model == "cn/hy4flash-free" && tested.Auth == "Bearer private-model-key-fixture",
                    "unified model test performs a real request with the selected full model and saved key");
                var switchedWithoutKey = JsonSerializer.SerializeToElement(new { model = new { baseUrl = "https://different.example.test/v1" } }, json);
                rejected = false;
                try { manager.ModelSettings(switchedWithoutKey); } catch (ArgumentException) { rejected = true; }
                check(rejected, "changing provider authority cannot silently send an existing key to another service");
                var customRoot = manager.ModelSettings(JsonSerializer.SerializeToElement(new { model = new { baseUrl = "https://example.test/custom/api", apiKey = "replacement-key" } }, json));
                check(customRoot.BaseUrl == "https://example.test/custom/api" && customRoot.Id == "cn/hy4flash-free",
                    "onboarding retains a custom OpenAI-compatible API root and full model namespace");
                var wrongRoot = JsonSerializer.SerializeToElement(new { model = new { baseUrl = address + "/v1/chat/completions" } }, json);
                rejected = false;
                try { manager.ModelSettings(wrongRoot); } catch (ArgumentException) { rejected = true; }
                check(rejected, "onboarding catches a pasted completion endpoint before attempting /chat/completions twice");
                var malformedBudget = JsonSerializer.SerializeToElement(new { model = new { maxTokens = "not-a-number" } }, json);
                rejected = false;
                try { manager.ModelSettings(malformedBudget); } catch (ArgumentException) { rejected = true; }
                check(rejected, "onboarding rejects malformed field types without leaking a private configuration exception");
                foreach (var endpoint in new[] { "/redirect", "/invalid" })
                {
                    rejected = false;
                    try { await manager.GetModelsAsync(JsonSerializer.SerializeToElement(new { model = new { baseUrl = address + endpoint } }, json), deadline.Token); }
                    catch (SuiteOperationException) { rejected = true; }
                    check(rejected, "model discovery does not follow credential-bearing redirects or accept malformed catalogs");
                }
            }
            finally { Environment.SetEnvironmentVariable("Q_PET_SUITE_ROOT", previousSuiteRoot); }

            var ownedSuite = Path.Combine(directory, "owned-suite");
            Directory.CreateDirectory(Path.Combine(ownedSuite, "config"));
            Directory.CreateDirectory(Path.Combine(ownedSuite, "state"));
            File.WriteAllText(Path.Combine(ownedSuite, "state", "install.json"), "{\"schemaVersion\":1,\"sourceMode\":\"Vendor\"}");
            var ownedConfig = (JsonObject)fixture.DeepClone();
            ownedConfig["cooperation"] = new JsonObject {
                ["enabled"] = true, ["dialogueAgent"] = "maibot", ["toolAgent"] = "astrbot",
                ["bridgeToken"] = "owner-test-0123456789abcdef0123456789abcdef",
            };
            var ownedFile = Path.Combine(ownedSuite, "config", "suite.json");
            File.WriteAllText(ownedFile, ownedConfig.ToJsonString());
            Environment.SetEnvironmentVariable("Q_PET_SUITE_ROOT", ownedSuite);
            try
            {
                await using var owned = new SocialEngine(Path.Combine(directory, "owned-pet"));
                check(owned.SuiteManaged && owned.Settings.ModelEnabled && owned.Cooperation.Enabled,
                    "an installed cooperative profile exposes one owner while both model and cooperation are enabled");
                var rejectedLegacyDisable = false;
                try { owned.Configure(JsonSerializer.SerializeToElement(new { modelEnabled = false }, json)); }
                catch (ArgumentException e) { rejectedLegacyDisable = e.Message.Contains("统一组件"); }
                check(rejectedLegacyDisable && owned.Settings.ModelEnabled && owned.Cooperation.Enabled,
                    "a legacy page cannot report disabled models while the cooperative engine keeps using them");
                var originalBinding = File.ReadAllText(Path.Combine(directory, "owned-pet", "social", "model-provider.json"));
                var refusedClear = false;
                try { owned.ClearProviders(); } catch (ArgumentException) { refusedClear = true; }
                check(refusedClear && File.ReadAllText(Path.Combine(directory, "owned-pet", "social", "model-provider.json")) == originalBinding,
                    "clearing the legacy provider cannot remove an active suite credential reference");
                owned.Configure(JsonSerializer.SerializeToElement(owned.Settings, json));
                owned.Configure(JsonSerializer.SerializeToElement(new { proactiveEnabled = true, idleMinutes = 4, qqGroupMode = "lively" }, json));
                check(owned.Settings.ModelEnabled && owned.Settings.ProactiveEnabled && owned.Settings.IdleMinutes == 4 && owned.Settings.QqGroupMode == "lively",
                    "unchanged legacy snapshots and activity preference updates preserve the selected suite model");
                var directDiagnostic = JsonSerializer.SerializeToElement(await owned.TestProviderAsync("cn/hy4flash-free", deadline.Token), json);
                check(directDiagnostic.GetProperty("ok").GetBoolean() && calls.TryDequeue(out var ownedCall) && ownedCall.Model == "cn/hy4flash-free",
                    "read-only model diagnostics still test the actual selected suite model");
                var rejectedDifferentModel = false;
                try { await owned.TestProviderAsync("cn/different-model", deadline.Token); }
                catch (ArgumentException) { rejectedDifferentModel = true; }
                check(rejectedDifferentModel && calls.IsEmpty,
                    "a legacy diagnostic cannot silently choose a different model for an installed suite");
                ownedConfig["model"]!["enabled"] = false;
                ownedConfig["cooperation"]!["enabled"] = false;
                File.WriteAllText(ownedFile, ownedConfig.ToJsonString());
                owned.ApplySuite(ownedFile);
                check(owned.SuiteManaged && !owned.Settings.ModelEnabled && !owned.Cooperation.Enabled && owned.Settings.ProactiveEnabled,
                    "the authoritative unified off switch disables cooperation and models without losing activity preferences");
            }
            finally { Environment.SetEnvironmentVariable("Q_PET_SUITE_ROOT", previousSuiteRoot); }

            fixture["model"]!["enabled"] = false;
            fixture["qq"]!["enabled"] = false;
            fixture["model"]!["baseUrl"] = address + "/v1";
            File.WriteAllText(configFile, fixture.ToJsonString());
            await using var social = new SocialEngine(Path.Combine(directory, "pet-data"));
            social.Configure(JsonSerializer.SerializeToElement(new {
                proactiveEnabled = true, groups = new[] { "123456", "555555" }, proactiveGroups = new[] { "123456", "555555" }
            }, json));
            social.ApplySuite(configFile);
            check(!social.Settings.QqEnabled && social.Settings.ProactiveEnabled && !social.Settings.ModelEnabled &&
                social.Settings.AgentBackend == "proxy" && social.Settings.Groups.SequenceEqual(new[] { "123456" }) &&
                social.Settings.ProactiveGroups.SequenceEqual(new[] { "123456" }) && social.Settings.Channel == "desktop",
                "suite updates preserve desktop activity preferences and remove only reassigned proactive group targets");
            social.Configure(JsonSerializer.SerializeToElement(new { qqEnabled = true, channel = "qq", proactiveEnabled = true }, json));
            social.ApplySuite(configFile);
            check(!social.Settings.ProactiveEnabled && social.Settings.Channel == "qq",
                "disabling the QQ gateway also disables proactive private delivery without changing its selected channel");
        }
        finally { await server.StopAsync(); }

        var priorCleanupRoot = Environment.GetEnvironmentVariable("Q_PET_SUITE_ROOT");
        var cleanupRoot = Directory.CreateDirectory(Path.Combine(root, "controller-cleanup")).FullName;
        var handler = new TrackingHandler();
        try
        {
            Environment.SetEnvironmentVariable("Q_PET_SUITE_ROOT", cleanupRoot);
            var cleanupSuite = new CompanionSuite(cleanupRoot, cleanupRoot,
                path => new UpstreamMaintenance(path, handler));
            _ = cleanupSuite.UpstreamState();
            cleanupSuite.Dispose();
            cleanupSuite.Dispose();
            check(handler.Disposed,
                "disposing the companion suite releases cached upstream HTTP handlers and is idempotent");
        }
        finally { Environment.SetEnvironmentVariable("Q_PET_SUITE_ROOT", priorCleanupRoot); }
    }

    private sealed class TrackingHandler : HttpMessageHandler
    {
        internal bool Disposed { get; private set; }

        protected override Task<HttpResponseMessage> SendAsync(HttpRequestMessage request, CancellationToken cancellationToken) =>
            throw new NotSupportedException("The lifecycle disposal fixture must not make network requests.");

        protected override void Dispose(bool disposing)
        {
            if (disposing) Disposed = true;
            base.Dispose(disposing);
        }
    }
}
