using System.Net;
using System.Net.Http.Headers;
using System.Net.Http.Json;
using System.Text.Json;
using System.Text.Json.Nodes;
using QPet.Integration;
using QPet.Social;

internal static class AstrBotNativeEventChecks
{
    private const string Token = "native-fixture-token-0123456789abcdef";
    private const string Route = "bridge/v1/astrbot/native-event";

    internal static async Task RunAsync(string root, Action<bool, string> check)
    {
        var setup = new CooperationOptions { Enabled = true, QqEnabled = true, BotQq = "90001", OwnerQq = "22201",
            Groups = new(StringComparer.Ordinal) { "33301" }, BridgeToken = Token, DialogueAgent = "qpet", ToolAgent = "disabled" };
        var social = new SocialSettings { QqEnabled = true, OwnerQq = "22201", Groups = ["33301"], QqPoke = true };
        using var connection = new CancellationTokenSource();
        var sends = new List<(CooperationScope Scope, JsonArray Segments)>();
        using var orchestrator = new CompanionOrchestrator(Path.Combine(root, "astr-native"), () => setup, (scope, segments, _) =>
        {
            sends.Add((scope, segments));
            return Task.FromResult(new OutboxResult("sent", 12345));
        });
        await using var host = new CooperationHost(orchestrator);
        await host.StartAsync(0);
        using var http = new HttpClient(new SocketsHttpHandler { UseProxy = false, AllowAutoRedirect = false })
            { BaseAddress = new Uri($"http://127.0.0.1:{host.Port}/") };
        JsonObject Event(string post = "message", string who = "22201", string? group = "33301",
            string account = "90001", int id = 1)
        {
            var result = new JsonObject { ["post_type"] = post, ["user_id"] = who, ["self_id"] = account,
                ["time"] = DateTimeOffset.UtcNow.ToUnixTimeSeconds() };
            if (group is not null) result["group_id"] = group;
            if (post == "message")
            {
                result["message_type"] = group is null ? "private" : "group";
                result["sub_type"] = group is null ? "friend" : "normal";
                result["message_id"] = id;
                result["message"] = new JsonArray(new JsonObject { ["type"] = "text", ["data"] = new JsonObject { ["text"] = "fixture" } });
                result["sender"] = new JsonObject { ["user_id"] = who, ["nickname"] = "Fixture" };
            }
            return result;
        }
        void Offer(JsonObject obj, SocialSettings? cfg = null, DateTimeOffset? at = null) =>
            orchestrator.NativeEvents.Offer(JsonSerializer.SerializeToElement(obj), cfg ?? social, connection.Token, at);
        Task<HttpResponseMessage> Claim() => http.GetAsync(Route);
        async Task<bool> Empty()
        {
            using var result = await Claim();
            return result.StatusCode == HttpStatusCode.NoContent;
        }
        async Task<string> Lease()
        {
            using var result = await Claim();
            var body = await result.Content.ReadFromJsonAsync<JsonObject>();
            return body?["eventId"]?.GetValue<string>() ?? throw new Exception("Missing scoped native event lease");
        }
        Task<HttpResponseMessage> Reply(string id, string text = "scoped text") =>
            http.PostAsJsonAsync(Route + "/reply", new { protocol = AstrBotNativeEvents.Protocol, eventId = id, text });

        Offer(Event());
        using (var result = await Claim()) check(result.StatusCode == HttpStatusCode.Unauthorized, "AstrBot native queue requires authentication");
        http.DefaultRequestHeaders.Authorization = new AuthenticationHeaderValue("Bearer", Token);
        check(await Empty(), "AstrBot native events are off by default even on a valid QQ scope");
        setup = setup with { AstrNativeEvents = true };

        Offer(Event(group: "44401"));
        Offer(Event(who: "44401", group: null));
        Offer(Event(account: "90002"));
        Offer(Event(who: "90001"));
        Offer(Event(who: "2854196310"));
        Offer(Event(post: "message_sent"));
        Offer(Event(post: "request"));
        Offer(Event(), social with { Groups = [] });
        var bad = Event(); bad["sender"]!["user_id"] = "44401"; Offer(bad);
        bad = Event(); bad["message"] = "[CQ:image,file=local]"; Offer(bad);
        bad = Event(); bad["time"] = DateTimeOffset.UtcNow.AddMinutes(-10).ToUnixTimeSeconds(); Offer(bad);
        bad = Event("notice"); bad["notice_type"] = "group_admin"; bad["sub_type"] = "set"; Offer(bad);
        check(await Empty(), "AstrBot native bridge drops unauthorized, stale, spoofed, self, CQ-media and account administration events");
        using (var injected = await http.PostAsJsonAsync(Route, Event()))
            check(injected.StatusCode == HttpStatusCode.MethodNotAllowed, "AstrBot HTTP cannot inject OneBot events");

        var authorized = Event(who: "44401");
        authorized["unneeded_private"] = "fixture-sensitive";
        Offer(authorized);
        Offer(authorized);
        using (var result = await Claim())
        {
            var body = await result.Content.ReadFromJsonAsync<JsonObject>();
            check(result.IsSuccessStatusCode && body?["protocol"]?.GetValue<string>() == AstrBotNativeEvents.Protocol &&
                body["oneBot"]?["group_id"]?.GetValue<string>() == "33301" &&
                body["oneBot"]?["unneeded_private"] is null, "AstrBot receives one minimized native event for the authorized group");
            var id = body!["eventId"]!.GetValue<string>();
            using (var forged = await http.PostAsJsonAsync(Route + "/reply",
                new { protocol = AstrBotNativeEvents.Protocol, eventId = id, text = "cross target", group_id = "44401" }))
                check(forged.StatusCode == HttpStatusCode.BadRequest && sends.Count == 0, "AstrBot native reply cannot specify a target");
            using (var noCq = await Reply(id, "[CQ:at,qq=all]"))
                check((await noCq.Content.ReadFromJsonAsync<JsonObject>())!["ok"]!.GetValue<bool>() == false && sends.Count == 0,
                    "AstrBot native reply refuses OneBot CQ command text");
            using (var replied = await Reply(id))
            {
                var receipt = await replied.Content.ReadFromJsonAsync<JsonObject>();
                check(receipt!["receipt"]!.GetValue<long>() == 12345 && sends.Count == 1 &&
                    sends[0].Scope == new CooperationScope("group", "33301", "90001"),
                    "AstrBot native reply runs through the authorized QQ sender and returns actual receipt");
            }
            using var repeated = await Reply(id);
            using var changed = await Reply(id, "different text");
            check(repeated.IsSuccessStatusCode && changed.StatusCode == HttpStatusCode.BadRequest && sends.Count == 1,
                "a native event can return the saved receipt, not send a second reply");
        }
        check(await Empty(), "AstrBot cannot claim a native event twice");
        var poke = Event("notice", group: null);
        poke["notice_type"] = "notify"; poke["sub_type"] = "poke"; poke["target_id"] = "90001";
        Offer(poke, social with { QqPoke = false });
        check(await Empty(), "disabled QQ poke does not leak to AstrBot");
        Offer(poke);
        var privateLease = await Lease();
        setup = setup with { OwnerQq = "22202" };
        using (var blocked = await Reply(privateLease))
            check((await blocked.Content.ReadFromJsonAsync<JsonObject>())!["ok"]!.GetValue<bool>() == false && sends.Count == 1,
                "changing owner invalidates a previously authorized native reply");
        Offer(Event(id: 2));
        var disconnected = await Lease();
        connection.Cancel();
        using (var blocked = await Reply(disconnected))
            check((await blocked.Content.ReadFromJsonAsync<JsonObject>())!["ok"]!.GetValue<bool>() == false && sends.Count == 1,
                "reconnect invalidates a previous socket lease");

        using var fresh = new CancellationTokenSource();
        var now = DateTimeOffset.UtcNow;
        var old = Event(id: 3); old["time"] = now.AddSeconds(-40).ToUnixTimeSeconds();
        var serialized = JsonSerializer.SerializeToElement(old);
        orchestrator.NativeEvents.Offer(serialized, social, fresh.Token, now.AddSeconds(-40));
        orchestrator.NativeEvents.Offer(serialized, social, fresh.Token, now);
        check(await Empty(), "native replay is rejected after the original lease expires but before the source event ages out");
    }
}
