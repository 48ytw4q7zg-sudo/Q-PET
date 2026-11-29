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
using QPet.Integration;
using QPet.Social;

// Exercise production SocialEngine routing and its scoped tool-visible memory.
// Only a deterministic loopback Mai/Astr peer runs; the QQ socket stays disabled.
internal static class CooperationMemoryChecks
{
    internal static async Task RunAsync(string root, Action<bool, string> check)
    {
        var json = new JsonSerializerOptions(JsonSerializerDefaults.Web);
        var events = new List<JsonObject>();
        var nativePrompts = new List<string>();
        var builder = WebApplication.CreateSlimBuilder(new WebApplicationOptions { Args = [] });
        builder.Logging.ClearProviders();
        builder.WebHost.ConfigureKestrel(o => o.Listen(IPAddress.Loopback, 0));
        await using var peer = builder.Build();
        peer.MapPost("/bridge/v1/events", (JsonObject body) =>
        {
            lock (events) events.Add((JsonObject)body.DeepClone());
            return Results.Json(new { accepted = true });
        });
        peer.MapPost("/api/v1/chat", async (HttpContext context) =>
        {
            context.Response.ContentType = "text/event-stream";
            await context.Response.WriteAsync("data: {\"type\":\"plain\",\"data\":\"ASTR_DESKTOP_REPLY\",\"streaming\":true}\n\ndata: {\"type\":\"end\",\"data\":\"\"}\n\n");
        });
        peer.MapPost("/v1/chat/completions", async (HttpContext context) =>
        {
            using var body = await JsonDocument.ParseAsync(context.Request.Body);
            lock (nativePrompts) nativePrompts.Add(body.RootElement.GetRawText());
            await context.Response.WriteAsJsonAsync(new
            {
                model = body.RootElement.GetProperty("model").GetString(),
                choices = new[] { new { finish_reason = "stop", message = new { role = "assistant",
                    content = """{"watch":true,"lines":[{"text":"NATIVE_QPET_REPLY"}],"endRound":true,"gesture":"inspect"}""" } } }
            });
        });
        await peer.StartAsync();
        var previous = Environment.GetEnvironmentVariable("Q_PET_SUITE_ROOT");
        try
        {
            var address = peer.Services.GetRequiredService<IServer>().Features.Get<IServerAddressesFeature>()!.Addresses.Single();
            var directory = Path.Combine(root, "cooperation-memory");
            var suite = Path.Combine(directory, "suite");
            var configFile = Path.Combine(suite, "config", "suite.json");
            Directory.CreateDirectory(Path.GetDirectoryName(configFile)!);
            Directory.CreateDirectory(Path.Combine(suite, "state"));
            File.WriteAllText(Path.Combine(suite, "state", "install.json"), "{\"sourceMode\":\"Vendor\"}");
            var config = JsonNode.Parse("""
                {"schemaVersion":1,"qq":{"enabled":false,"botQQ":"90001","ownerQQ":"22201",
                "qpetGroups":[],"astrbotGroups":[],"maibotGroups":[],"qqPath":""},
                "model":{"enabled":true,"baseUrl":"http://127.0.0.1:8317/v1","id":"cn/cooperation-memory-fixture","maxTokens":4096,"apiKey":"memory-fixture-key"},
                "ports":{"onebot":6700,"qpetBridge":17670,"maiBridge":17671,"astrbotWeb":6185},
                "onebotToken":"memory-onebot-fixture","cooperation":{"enabled":true,"dialogueAgent":"maibot","toolAgent":"astrbot",
                "botQQ":"90001","ownerQQ":"22201","groups":["12001","12002"],"bridgeToken":"memory-fixture-0123456789abcdef0123456789abcdef",
                "astrbotAgentUrl":"http://127.0.0.1:6185/","astrbotApiKey":"memory-astr-fixture","astrbotKeyId":"memory-key-id","astrbotConfigId":"default"}}
                """)!.AsObject();
            config["model"]!["baseUrl"] = address + "/v1";
            config["ports"]!["maiBridge"] = new Uri(address).Port;
            config["cooperation"]!["astrbotAgentUrl"] = address + "/";
            void Save() => File.WriteAllText(configFile, config.ToJsonString());
            Save();
            Environment.SetEnvironmentVariable("Q_PET_SUITE_ROOT", suite);
            var legacy = new CompanionMemory(Path.Combine(directory, "social"));
            legacy.Record("owner", "same-message", "old owner", "我想了解LEGACY_ONLY", false, DateTimeOffset.UtcNow, true);
            legacy.Record("qq-group:12001", "same-message", "old account", "我想了解LEGACY_GROUP_ONLY", false, DateTimeOffset.UtcNow, true);
            await using var social = new SocialEngine(directory);
            using var deadline = new CancellationTokenSource(TimeSpan.FromSeconds(30));
            // Permit fixture QQ scopes only in the orchestrator's dynamic policy.
            // The SocialEngine transport remains disabled: no QQ connection,
            // credential store, real provider or platform send is involved.
            config["qq"]!["enabled"] = true;
            Save();
            async Task Receive(CooperationScope scope, string marker)
            {
                var direct = scope.Kind == "private";
                var input = new Incoming(direct ? "owner" : "qq-group:" + scope.Id, "same-message", direct ? scope.Id : "22201",
                    "我想了解" + marker, direct, true, false, false, null, DateTimeOffset.UtcNow) { AccountId = scope.BotQq };
                await social.ReceiveQqAsync(input, deadline.Token);
            }
            string Context(CooperationScope scope) => JsonSerializer.Serialize(social.Cooperation.PetState(scope.AstrSessionId), json);
            var first = new CooperationScope("private", "22201", "90001");
            await Receive(first, "OWNER_A_ONLY");
            var firstContext = Context(first);
            check(firstContext.Contains("OWNER_A_ONLY") && !firstContext.Contains("LEGACY_ONLY"),
                "cooperative ingress ignores legacy owner dedupe and legacy private memory");
            config["qq"]!["ownerQQ"] = "22202";
            config["cooperation"]!["ownerQQ"] = "22202";
            Save();
            var second = new CooperationScope("private", "22202", "90001");
            await Receive(second, "OWNER_B_ONLY");
            var secondContext = Context(second);
            check(secondContext.Contains("OWNER_B_ONLY") && !secondContext.Contains("OWNER_A_ONLY") && !secondContext.Contains("LEGACY_ONLY"),
                "changing the authorized owner cannot expose the previous owner's cooperative context");
            var revoked = false;
            try { Context(first); } catch (InvalidDataException) { revoked = true; }
            check(revoked, "a revoked private scope cannot inspect its old tool context through the new owner session");
            var scopedMemory = new CompanionMemory(Path.Combine(directory, "social", "cooperation"));
            var deniedForget = await social.ReceiveQqAsync(new Incoming("owner", "revoked-forget", first.Id, "忘记OWNER_A_ONLY",
                true, true, false, false, null, DateTimeOffset.UtcNow) { AccountId = first.BotQq }, deadline.Token);
            check(deniedForget.Lines.Count == 0 && scopedMemory.Snapshot(first.Key, DateTimeOffset.UtcNow).Card.Any(x => x.Text.Contains("OWNER_A_ONLY")),
                "a revoked owner cannot mutate scoped memory through the local forget shortcut before the next transport refresh");
            config["qq"]!["botQQ"] = "90002";
            config["cooperation"]!["botQQ"] = "90002";
            Save();
            var newAccount = new CooperationScope("private", "22202", "90002");
            await Receive(newAccount, "BOT_B_ONLY");
            var accountContext = Context(newAccount);
            check(accountContext.Contains("BOT_B_ONLY") && !accountContext.Contains("OWNER_B_ONLY"),
                "the same private target on a different QQ account has separate cooperative memory and event ids");
            var groupA = new CooperationScope("group", "12001", "90002");
            var groupB = new CooperationScope("group", "12002", "90002");
            await Receive(groupA, "GROUP_A_ONLY");
            await Receive(groupB, "GROUP_B_ONLY");
            check(Context(groupA).Contains("GROUP_A_ONLY") && !Context(groupA).Contains("LEGACY_GROUP_ONLY") &&
                  Context(groupB).Contains("GROUP_B_ONLY") && !Context(groupB).Contains("GROUP_A_ONLY"),
                "cooperative group summaries isolate groups and never reuse legacy account-less archives");
            social.Cooperation.BindScope(new JsonObject { ["scope"] = newAccount.ToJson(), ["streamId"] = "private-no-transport" });
            var failed = await social.Cooperation.AcceptReplyAsync(new JsonObject { ["streamId"] = "private-no-transport", ["deliveryId"] = "failed-qq",
                ["segments"] = new JsonArray(new JsonObject { ["type"] = "text", ["data"] = new JsonObject { ["text"] = "UNSENT_QQ_OUTPUT" } }) }, deadline.Token);
            check(failed.Status == "failed" && !Context(newAccount).Contains("UNSENT_QQ_OUTPUT"),
                "a failed platform send is not remembered as an actual cooperative reply");
            var desktop = new CooperationScope("desktop", "desktop", "qpet");
            await social.TalkAsync("我想了解DESKTOP_ONLY", deadline.Token);
            social.Cooperation.BindScope(new JsonObject { ["scope"] = desktop.ToJson(), ["streamId"] = "desktop-memory" });
            var sent = await social.Cooperation.AcceptReplyAsync(new JsonObject { ["streamId"] = "desktop-memory", ["deliveryId"] = "desktop-reply",
                ["segments"] = new JsonArray(new JsonObject { ["type"] = "text", ["data"] = new JsonObject { ["text"] = "DESKTOP_REPLY" } }) }, deadline.Token);
            var desktopContext = Context(desktop);
            check(sent.Status == "sent" && desktopContext.Contains("DESKTOP_ONLY") && desktopContext.Contains("DESKTOP_REPLY") &&
                  !desktopContext.Contains("OWNER_") && !desktopContext.Contains("GROUP_") && !desktopContext.Contains("LEGACY_") &&
                  !legacy.Snapshot("owner", DateTimeOffset.UtcNow).Recent.Any(x => x.Text.Contains("DESKTOP_REPLY")),
                "actual desktop callback delivery records only its own scoped input and sent output");
            var view = JsonSerializer.Serialize(social.State("cooperation:" + desktop.Key), json);
            check(view.Contains("DESKTOP_ONLY") && !view.Contains("LEGACY_ONLY"), "the local memory view can inspect authorized cooperative memory");
            config["qq"]!["enabled"] = false;
            Save();
            social.RefreshSuite();
            social.Configure(JsonSerializer.SerializeToElement(new { proactiveEnabled = true, channel = "desktop", idleMinutes = 1,
                cooldownMinutes = 1, from = "00:00", until = "00:00" }, json));
            var now = DateTimeOffset.UtcNow.AddMinutes(2);
            await social.TickAsync(now, deadline.Token);
            JsonObject[] proactive;
            lock (events) proactive = events.Where(x => x["type"]?.GetValue<string>() == "proactive").ToArray();
            check(proactive.Length == 1 && proactive[0]["text"]!.GetValue<string>().Contains("DESKTOP_ONLY") &&
                  !proactive[0].ToJsonString().Contains("LEGACY_") && legacy.Snapshot("owner", now).Intents.Count > 0,
                "cooperative proactive scheduling consumes only its own scoped intent and never legacy/private QQ context");
            await social.TickAsync(now.AddMinutes(2), deadline.Token);
            lock (events) check(events.Count(x => x["type"]?.GetValue<string>() == "proactive") == 1,
                "a consumed cooperative intent is not emitted twice or replaced with unrelated legacy intentions");
            config["cooperation"]!["dialogueAgent"] = "astrbot";
            Save();
            await social.TalkAsync("请继续桌面话题", deadline.Token);
            check(Context(desktop).Contains("ASTR_DESKTOP_REPLY") && social.Bubble()?.Text == "ASTR_DESKTOP_REPLY",
                "the direct AstrBot desktop route records its actual reply in the same scoped memory");
            config["cooperation"]!["dialogueAgent"] = "qpet";
            config["cooperation"]!["toolAgent"] = "disabled";
            config["qq"]!["enabled"] = true;
            config["qq"]!["botQQ"] = "90003";
            config["cooperation"]!["botQQ"] = "90003";
            config["qq"]!["ownerQQ"] = "33303";
            config["cooperation"]!["ownerQQ"] = "33303";
            Save();
            var nativeScope = new CooperationScope("private", "33303", "90003");
            int beforeMai;
            lock (events) beforeMai = events.Count;
            var native = await social.ReceiveQqAsync(new Incoming("owner", "native-one", nativeScope.Id, "我想了解NATIVE_OWNER_ONLY",
                true, true, false, false, null, DateTimeOffset.UtcNow) { AccountId = nativeScope.BotQq }, deadline.Token);
            check(native.Route == "model" && native.CooperationMemoryKey == nativeScope.Key && native.Lines.Single().Text == "NATIVE_QPET_REPLY" &&
                  scopedMemory.Snapshot(nativeScope.Key, DateTimeOffset.UtcNow).Card.Any(x => x.Text.Contains("NATIVE_OWNER_ONLY")),
                "selecting native Q-PET keeps its direct model route and writes account-scoped cooperative memory");
            config["qq"]!["ownerQQ"] = "44404";
            config["cooperation"]!["ownerQQ"] = "44404";
            Save();
            var nextNativeScope = new CooperationScope("private", "44404", "90003");
            native = await social.ReceiveQqAsync(new Incoming("owner", "native-two", nextNativeScope.Id, "你记得什么",
                true, true, false, false, null, DateTimeOffset.UtcNow) { AccountId = nextNativeScope.BotQq }, deadline.Token);
            string lastPrompt;
            lock (nativePrompts) lastPrompt = nativePrompts.Last();
            check(native.CooperationMemoryKey == nextNativeScope.Key && !lastPrompt.Contains("NATIVE_OWNER_ONLY") && !lastPrompt.Contains("LEGACY_ONLY"),
                "native Q-PET cannot send the previous owner's or legacy owner's memory to its configured model");
            var desktopNative = await social.TalkAsync("我想了解NATIVE_DESKTOP_PLAN", deadline.Token);
            check(desktopNative.CooperationMemoryKey == desktop.Key &&
                  scopedMemory.Snapshot(desktop.Key, DateTimeOffset.UtcNow).Recent.Any(x => x.IsSelf && x.Text == "NATIVE_QPET_REPLY") &&
                  !legacy.Snapshot("owner", DateTimeOffset.UtcNow).Recent.Any(x => x.Text == "NATIVE_QPET_REPLY"),
                "native Q-PET desktop replies use the same separate cooperative history as the other engines");
            config["qq"]!["enabled"] = false;
            Save();
            await social.TickAsync(DateTimeOffset.UtcNow.AddMinutes(5), deadline.Token);
            lock (nativePrompts) lastPrompt = nativePrompts.Last();
            lock (events) check(events.Count == beforeMai && lastPrompt.Contains("NATIVE_DESKTOP_PLAN") &&
                !lastPrompt.Contains("NATIVE_OWNER_ONLY") && !lastPrompt.Contains("LEGACY_ONLY") && social.Bubble()?.Text == "NATIVE_QPET_REPLY",
                "native Q-PET proactive dialogue uses scoped intentions without dispatching to MaiBot or AstrBot");
        }
        finally
        {
            Environment.SetEnvironmentVariable("Q_PET_SUITE_ROOT", previous);
            await peer.StopAsync();
        }
    }
}
