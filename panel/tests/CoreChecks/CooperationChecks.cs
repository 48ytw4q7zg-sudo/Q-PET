using System.Net;
using System.Net.Http.Headers;
using System.Net.Http.Json;
using System.Text;
using System.Text.Json.Nodes;
using Microsoft.AspNetCore.Builder;
using Microsoft.AspNetCore.Hosting;
using Microsoft.AspNetCore.Hosting.Server;
using Microsoft.AspNetCore.Hosting.Server.Features;
using Microsoft.AspNetCore.Http;
using Microsoft.Extensions.DependencyInjection;
using Microsoft.Extensions.Logging;
using QPet.Integration;

// Real HTTP servers and production clients, with deterministic Agent/QQ peers.
// These tests never contact a real QQ account, provider, credential store or profile.
internal static class CooperationChecks
{
    private const string Token = "cooperation-http-test-token-0123456789abcdef";
    private static JsonObject Body(params (string, JsonNode?)[] values)
    {
        var result = new JsonObject { ["protocol"] = CompanionOrchestrator.Protocol };
        foreach (var (key, value) in values) result[key] = value;
        return result;
    }
    private static JsonArray TextSegments(string text) => new(new JsonObject { ["type"] = "text", ["data"] = new JsonObject { ["text"] = text } });

    internal static async Task RunAsync(string root, Action<bool, string> check)
    {
        var first = new CooperationScope("group", "12001", "90001");
        check(first.Key != new CooperationScope("group", "12001", "90002").Key, "cooperation scopes include QQ account as well as conversation");
        var sse = ": heartbeat\n\n" +
            "data: {\"type\":\"plain\",\"data\":\"secret reasoning\",\"chain_type\":\"reasoning\",\"streaming\":true}\n\n" +
            "data: {\"type\":\"plain\",\"data\":\"tool args\",\"chain_type\":\"tool_call\"}\n\n" +
            "data: {\"type\":\"plain\",\"data\":\"Hello \",\"streaming\":true}\n\n" +
            "data: {\"type\":\"plain\",\"data\":\"world\",\"streaming\":true}\n\n" +
            "data: {\"type\":\"complete\",\"data\":\"Hello world\",\"streaming\":true}\n\n" +
            "data: {\"type\":\"end\",\"data\":\"\"}\n\n";
        var parsed = await AstrBotAgentClient.ReadEventsAsync(new MemoryStream(Encoding.UTF8.GetBytes(sse)), CancellationToken.None);
        check(parsed.Ok && parsed.Text == "Hello world", "AstrBot SSE separates final text from reasoning, tools and duplicate complete summaries");
        parsed = await AstrBotAgentClient.ReadEventsAsync(new MemoryStream(Encoding.UTF8.GetBytes("data: {\"type\":\"plain\",\"data\":\"partial\"}\n\n")), CancellationToken.None);
        check(!parsed.Ok, "AstrBot incomplete SSE is not reported as a successful Agent reply");

        await using var peers = await Peers.OpenAsync(sse);
        var options = new CooperationOptions { Enabled = true, DialogueAgent = "maibot", ToolAgent = "astrbot", QqEnabled = true,
            BotQq = "90001", OwnerQq = "22201", Groups = new(StringComparer.Ordinal) { "12001", "12002" }, BridgeToken = Token,
            MaiPort = peers.Port, AstrBotAgentUrl = peers.Url, AstrBotApiKey = "test-api-key", AstrBotKeyId = "test-key-id" };
        var state = Path.Combine(root, "cooperation-http");
        var sends = 0;
        Task<OutboxResult> Send(CooperationScope scope, JsonArray segments, CancellationToken ct)
        {
            Interlocked.Increment(ref sends);
            return Task.FromResult(new OutboxResult("sent", scope.Kind == "desktop" ? null : 812345));
        }
        using var orchestrator = new CompanionOrchestrator(state, () => options, Send, scope => new { scope = scope.Key }, (_, action) => action == "inspect");
        await using var bridge = new CooperationHost(orchestrator);
        await bridge.StartAsync(0);
        using var http = new HttpClient(new SocketsHttpHandler { UseProxy = false, AllowAutoRedirect = false }) { BaseAddress = new Uri($"http://127.0.0.1:{bridge.Port}/") };
        using (var request = new HttpRequestMessage(HttpMethod.Post, "bridge/v1/handshake"))
        {
            request.Headers.Add("X-Q-Pet-Bridge", "companion");
            request.Content = JsonContent.Create(Body());
            using var result = await http.SendAsync(request);
            check(result.StatusCode == HttpStatusCode.Unauthorized, "cooperation rejects magic-header bypass without bearer authentication");
        }
        http.DefaultRequestHeaders.Authorization = new AuthenticationHeaderValue("Bearer", Token);
        using (var request = new HttpRequestMessage(HttpMethod.Post, "bridge/v1/handshake"))
        {
            request.Headers.Add("Origin", "http://127.0.0.1:1234");
            request.Content = JsonContent.Create(Body());
            using var result = await http.SendAsync(request);
            check(result.StatusCode == HttpStatusCode.Unauthorized, "cooperation rejects browser-origin access even with a bearer token");
        }
        using (var result = await http.PostAsJsonAsync("bridge/v1/handshake", Body()))
            check(result.IsSuccessStatusCode && orchestrator.Snapshot.MaiBridgeReady, "dedicated loopback cooperation handshake uses the current private token");
        using (var result = await http.PostAsJsonAsync("bridge/v1/streams/bind", Body(("scope", first.ToJson()), ("streamId", "mai-a"))))
            check(result.StatusCode == HttpStatusCode.BadRequest, "MaiBot cannot bind an unregistered recipient to grant itself send permission");
        var incoming = new CooperationIncoming(first, "msg-1", "22201", "Owner", "hello", TextSegments("hello"), true, false, false, DateTimeOffset.UtcNow);
        var dispatch = await orchestrator.SubmitAsync(incoming, CancellationToken.None);
        check(dispatch.Accepted && dispatch.Status == "accepted" && sends == 0 && peers.Events == 1, "MaiBot acceptance releases ingress without pretending a QQ message was sent");
        dispatch = await orchestrator.SubmitAsync(incoming, CancellationToken.None);
        check(dispatch.Accepted && peers.Events == 1, "persisted ingress ids deduplicate repeated OneBot events");
        using (var result = await http.PostAsJsonAsync("bridge/v1/streams/bind", Body(("scope", first.ToJson()), ("streamId", "mai-a"))))
            check(result.IsSuccessStatusCode, "MaiBot binds the real Host stream id to the authorized Q-PET conversation");
        var second = new CooperationScope("group", "12002", "90001");
        await orchestrator.SubmitAsync(incoming with { Scope = second, MessageId = "msg-2" }, CancellationToken.None);
        using (var result = await http.PostAsJsonAsync("bridge/v1/streams/bind", Body(("scope", second.ToJson()), ("streamId", "mai-a"))))
            check(result.StatusCode == HttpStatusCode.BadRequest, "one MaiBot stream cannot be rebound to a different group");
        var delivery = Body(("streamId", "mai-a"), ("deliveryId", "reply-1"), ("segments", TextSegments("A real reply")));
        var forged = (JsonObject)delivery.DeepClone();
        forged["status"] = "sent";
        forged["qqMessageId"] = 1;
        using (var result = await http.PostAsJsonAsync("bridge/v1/deliveries", forged))
            check(result.StatusCode == HttpStatusCode.BadRequest && sends == 0, "bridge cannot forge a sent status or actual QQ receipt id");
        using (var result = await http.PostAsJsonAsync("bridge/v1/deliveries", delivery))
        {
            var receipt = await result.Content.ReadFromJsonAsync<JsonObject>();
            check(receipt?["status"]?.GetValue<string>() == "sent" && receipt["qqMessageId"]?.GetValue<long>() == 812345 && sends == 1,
                "generated MaiBot output goes through the platform sender and returns the actual QQ acknowledgement");
        }
        using (var result = await http.PostAsJsonAsync("bridge/v1/deliveries", delivery))
            check(result.IsSuccessStatusCode && sends == 1, "repeated delivery callbacks return the same receipt without sending twice");
        var changed = (JsonObject)delivery.DeepClone(); changed["segments"] = TextSegments("changed content");
        using (var result = await http.PostAsJsonAsync("bridge/v1/deliveries", changed))
            check(result.StatusCode == HttpStatusCode.BadRequest && sends == 1, "a delivery id cannot be reused with changed output content");

        var tool = Body(("streamId", "mai-a"), ("taskId", "lookup-1"), ("query", "test the real Agent endpoint"));
        using (var result = await http.PostAsJsonAsync("bridge/v1/tools/astrbot", tool))
        {
            var answer = await result.Content.ReadFromJsonAsync<JsonObject>();
            check(answer?["ok"]?.GetValue<bool>() == true && answer["content"]?.GetValue<string>() == "Hello world" && peers.AgentCalls == 1,
                "MaiBot tool callback actually executes AstrBot full Agent SSE and returns its final result");
        }
        check(peers.LastAgent?["username"]?.GetValue<string>() == "api_key:test-key-id" && peers.LastAgent?["session_id"]?.GetValue<string>() == first.AstrSessionId,
            "AstrBot chat owner matches its API key and each Q-PET scope has a stable separate session");
        using (var result = await http.PostAsJsonAsync("bridge/v1/tools/astrbot", tool))
            check(result.IsSuccessStatusCode && peers.AgentCalls == 1, "replayed tool callbacks do not execute Agent tools twice");
        using (var result = await http.GetAsync("bridge/v1/pet/state?sessionId=" + first.AstrSessionId))
            check(result.IsSuccessStatusCode, "AstrBot tools access only a Q-PET-registered session state");
        using (var result = await http.GetAsync("bridge/v1/pet/state?sessionId=another-session"))
            check(result.StatusCode == HttpStatusCode.BadRequest, "AstrBot cannot inspect another arbitrary session");
        using (var result = await http.PostAsJsonAsync("bridge/v1/pet/actions", Body(("sessionId", first.AstrSessionId), ("action", "inspect"))))
        {
            var answer = await result.Content.ReadFromJsonAsync<JsonObject>();
            check(answer?["ok"]?.GetValue<bool>() == true, "AstrBot action callback invokes the actual restricted desktop action delegate");
        }
        options = options with { Groups = [] };
        using (var result = await http.PostAsJsonAsync("bridge/v1/deliveries", delivery))
            check(result.StatusCode == HttpStatusCode.BadRequest, "revoked group permission applies immediately to outbound callbacks");
        options = options with { Groups = new(StringComparer.Ordinal) { "12001", "12002" } };
        using (var restarted = new CompanionOrchestrator(state, () => options, Send))
        {
            var receipt = await restarted.AcceptReplyAsync(delivery, CancellationToken.None);
            check(receipt.Status == "sent" && receipt.QqMessageId == 812345 && sends == 1, "scope mappings and actual delivery receipts survive a Q-PET restart");
            var replay = await restarted.SubmitAsync(incoming, CancellationToken.None);
            check(replay.Accepted && peers.Events == 2, "ingress acknowledgement survives restart without replaying accepted events");
        }
        check(orchestrator.RecentTasks.Any(x => x.Type == "delivery" && x.Status == "sent" && x.MessageId == 812345) &&
              orchestrator.RecentTasks.Any(x => x.Type == "tool" && x.Status == "tool_completed"),
            "runtime status exposes distinct ingress, tool completion and actual platform receipt evidence");

        var uncertainRoot = Path.Combine(root, "cooperation-uncertain");
        var outbox = new QqOutbox(uncertainRoot);
        var attempted = 0;
        Task<OutboxResult> Lost(CancellationToken ct) { attempted++; throw new IOException("fixture lost ack"); }
        var uncertain = await outbox.DeliverAsync("uncertain-1", "fingerprint", Lost, CancellationToken.None);
        uncertain = await new QqOutbox(uncertainRoot).DeliverAsync("uncertain-1", "fingerprint", Lost, CancellationToken.None);
        check(uncertain.Status == "uncertain" && attempted == 1, "an uncertain platform send is retained across restart and is never automatically resent");

        options = options with { DialogueAgent = "astrbot", QqEnabled = false };
        dispatch = await orchestrator.SubmitAsync(new(new("desktop", "desktop", "qpet"), "desktop-1", "desktop", "Owner", "hello", null, true, false, false, DateTimeOffset.UtcNow), CancellationToken.None);
        check(dispatch.Accepted && dispatch.Status == "sent" && peers.AgentCalls == 2 && sends == 2,
            "selecting AstrBot routes desktop dialogue through its full Agent without requiring QQ credentials");
        var pro = await orchestrator.SubmitProactiveAsync(new("desktop", "desktop", "qpet"), "start a friendly conversation", CancellationToken.None);
        check(pro.Accepted && peers.AgentCalls == 3, "proactive desktop requests use the selected Agent and unified output path");
    }

    private sealed class Peers : IAsyncDisposable
    {
        private readonly WebApplication app;
        internal string Url { get; }
        internal int Port => new Uri(Url).Port;
        internal int Events;
        internal int AgentCalls;
        internal JsonObject? LastAgent;
        private Peers(WebApplication app, string url) { this.app = app; Url = url; }
        internal static async Task<Peers> OpenAsync(string sse)
        {
            var builder = WebApplication.CreateSlimBuilder();
            builder.Logging.ClearProviders();
            builder.WebHost.ConfigureKestrel(server => server.Listen(IPAddress.Loopback, 0));
            var app = builder.Build();
            Peers? peer = null;
            app.MapPost("/bridge/v1/events", (HttpRequest request, JsonObject body) =>
            {
                if (request.Headers.Authorization != "Bearer " + Token) return Results.Unauthorized();
                Interlocked.Increment(ref peer!.Events);
                return Results.Json(new { accepted = true });
            });
            app.MapPost("/api/v1/chat", async (HttpContext context, JsonObject body) =>
            {
                if (context.Request.Headers.Authorization != "Bearer test-api-key") { context.Response.StatusCode = 401; return; }
                Interlocked.Increment(ref peer!.AgentCalls);
                peer.LastAgent = body;
                context.Response.ContentType = "text/event-stream";
                // Split a frame across real HTTP writes to exercise buffering.
                await context.Response.WriteAsync(sse[..17]);
                await context.Response.Body.FlushAsync();
                await context.Response.WriteAsync(sse[17..]);
            });
            app.MapPost("/api/v1/chat/sessions/{id}/stop", () => Results.Json(new { status = "ok", data = new { stopped_count = 1 } }));
            await app.StartAsync();
            var address = app.Services.GetRequiredService<IServer>().Features.Get<IServerAddressesFeature>()!.Addresses.Single();
            peer = new(app, address.TrimEnd('/') + "/");
            return peer;
        }
        public async ValueTask DisposeAsync() { await app.StopAsync(); await app.DisposeAsync(); }
    }
}
