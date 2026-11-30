using System.Collections.Concurrent;
using System.Net;
using System.Net.Http.Headers;
using System.Net.Http.Json;
using System.Text;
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

// Actual Kestrel peers, multipart parsing, SSE and production bridge/client.
// All files, replies and credentials are fixtures; no real QQ/API is contacted.
internal static class MediaChecks
{
    private const string BridgeToken = "qpet-media-fixture-token-0123456789abcdef";
    private const string ApiKey = "media-fixture-api-key";
    private static readonly byte[] Png = Convert.FromBase64String("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+a9e0AAAAASUVORK5CYII=");
    private static readonly byte[] Wav = Encoding.ASCII.GetBytes("RIFFfixture!WAVEfmt fixture audio bytes");
    private static JsonObject Segment(string type, string payload, string? name = null)
    {
        var data = new JsonObject { ["file"] = payload };
        if (name is not null) data["name"] = name;
        return new() { ["type"] = type, ["data"] = data };
    }
    private static JsonObject Media(string type, byte[] bytes, string? name = null)
        => Segment(type, "base64://" + Convert.ToBase64String(bytes), name);
    private static JsonObject Body(string session, string id, JsonArray segments) => new()
    {
        ["protocol"] = CompanionOrchestrator.Protocol, ["sessionId"] = session,
        ["deliveryId"] = id, ["segments"] = segments
    };
    private static string Events(params object[] values)
        => string.Concat(values.Select(v => "data: " + JsonSerializer.Serialize(v) + "\n\n"));
    private static async Task<bool> Invalid(Func<Task> call)
    {
        try { await call(); return false; }
        catch (InvalidDataException) { return true; }
    }

    internal static async Task RunAsync(string root, Action<bool, string> check)
    {
        var sse = Events(
            new { type = "plain", data = "private reasoning", chain_type = "reasoning", streaming = true },
            new { type = "plain", data = "Hello", streaming = true },
            new { type = "image", data = @"[IMAGE]D:\private\internal.png" },
            new { type = "attachment_saved", data = new { id = "output-image", type = "image" } },
            new { type = "attachment_saved", data = new { id = "output-image", type = "image" } },
            new { type = "plain", data = " world", streaming = true },
            new { type = "record", data = @"[RECORD]D:\private\internal.wav" },
            new { type = "attachment_saved", data = new { id = "output-record", type = "record" } },
            new { type = "file", data = @"[FILE]D:\private\internal.txt|report.txt" },
            new { type = "attachment_saved", data = new { id = "output-file", type = "file" } },
            new { type = "complete", data = "Hello world", streaming = true },
            new { type = "end", data = "" });
        var parsed = await AstrBotAgentClient.ReadEventsAsync(new MemoryStream(Encoding.UTF8.GetBytes(sse)), CancellationToken.None);
        check(parsed.Ok && parsed.Text == "Hello world" && parsed.Segments!.Count(s => s?["type"]?.ToString() == "astr_attachment") == 3,
            "media SSE deduplicates attachment_saved events without losing visible text or repeating complete summaries");
        check(!parsed.Segments!.ToJsonString().Contains("D:") && !parsed.Text.Contains("reasoning"),
            "raw upstream media filenames and internal reasoning never become outgoing reply text");
        var missing = await AstrBotAgentClient.ReadEventsAsync(new MemoryStream(Encoding.UTF8.GetBytes(Events(
            new { type = "image", data = "[IMAGE]unresolved.png" }, new { type = "end", data = "" }))), CancellationToken.None);
        check(!missing.Ok, "an unsaved media result is not acknowledged as a completed reply");
        var maskedMissing = await AstrBotAgentClient.ReadEventsAsync(new MemoryStream(Encoding.UTF8.GetBytes(Events(
            new { type = "image", data = "[IMAGE]saved.png" },
            new { type = "attachment_saved", data = new { id = "same-image", type = "image" } },
            new { type = "attachment_saved", data = new { id = "same-image", type = "image" } },
            new { type = "record", data = "[RECORD]missing.wav" }, new { type = "end", data = "" }))), CancellationToken.None);
        check(!maskedMissing.Ok, "duplicate saved events cannot mask a different media result that failed to persist");

        await using var peer = await Peer.OpenAsync(sse);
        using var network = new HttpClient(new SocketsHttpHandler { UseProxy = false, AllowAutoRedirect = false });
        var client = new AstrBotAgentClient(network);
        var result = await client.ExecuteAsync(peer.Url, ApiKey, "fixture-key-id", "fixture-session", "default", "inspect fixtures", CancellationToken.None,
            new JsonArray(Media("image", Png), Media("record", Wav), Media("file", Encoding.UTF8.GetBytes("fixture document"), "../reference.txt")));
        check(result.Ok && peer.Uploads.Count == 3 && peer.Uploads[0].Bytes.SequenceEqual(Png) && peer.Uploads[1].Bytes.SequenceEqual(Wav),
            "the production AstrBot client uploads real image, audio and file bytes as authenticated multipart requests");
        var parts = peer.LastChat?["message"] as JsonArray;
        check(parts?.Count == 4 && parts[0]?["type"]?.ToString() == "plain" && parts[0]?["text"]?.ToString() == "inspect fixtures" &&
            parts.Skip(1).Select(p => p?["type"]?.ToString()).SequenceEqual(new[] { "image", "record", "file" }) &&
            parts.Skip(1).All(p => p?["attachment_id"]?.ToString().StartsWith("uploaded-", StringComparison.Ordinal) == true) &&
            parts[3]?["filename"]?.ToString() == "reference.txt",
            "Agent chat receives correctly typed attachment-id parts after upload and sanitized filenames");
        check(peer.Downloads.Count == 3 && peer.Downloads.Distinct().Count() == 3 &&
            result.Segments!.Where(p => p?["type"]?.ToString() != "text").All(p => p?["data"]?["file"]?.ToString().StartsWith("base64://", StringComparison.Ordinal) == true),
            "deduplicated output attachments are downloaded with authentication and converted to bytes instead of QQ-visible local paths");
        check(!result.Segments!.ToJsonString().Contains("D:") && peer.AuthFailures == 0,
            "upload, chat and download keep the private OpenAPI key in request headers only");

        var storeRoot = Path.Combine(root, "media-store");
        var store = new CooperationMediaStore(storeRoot);
        var attachments = await store.SaveAsync(result.Segments!, CancellationToken.None);
        check(attachments.Length == 3 && attachments.All(a => a.Id.Length == 64 && a.Url == "/api/cooperation/media/" + a.Id),
            "desktop media uses content-addressed app URLs rather than model-controlled URLs");
        var saved = store.Find(attachments[0].Id);
        check(saved is not null && saved.Value.Meta.ContentType == "image/png" && File.ReadAllBytes(saved.Value.Path).SequenceEqual(Png),
            "desktop media storage retains exact attachment bytes and identifies supported image types");
        check(store.Find("../outside") is null && store.Find(new string('a', 64)) is null,
            "desktop media lookup rejects traversal and unknown attachment ids");
        var again = await store.SaveAsync(new JsonArray(Media("image", Png)), CancellationToken.None);
        check(again[0].Id == attachments[0].Id && Directory.GetFiles(storeRoot, "*.json").Length == 3,
            "storing the same media again reuses its content id without growing duplicate binary history");

        foreach (var url in new[] { "file:///C:/private.txt", "http://127.0.0.1/", "http://10.0.0.1/", "http://192.168.1.1/", "http://[::1]/", "http://[::ffff:127.0.0.1]/", "http://user:password@example.com/" })
            check(await Invalid(async () => { await CooperationMedia.ReadAsync(url, CancellationToken.None); }), "media rejects private or non-HTTP address without downloading: " + url.Split('@').Last());
        check(CooperationMedia.IsPublicAddress(IPAddress.Parse("8.8.8.8")) && !CooperationMedia.IsPublicAddress(IPAddress.Parse("100.64.1.1")),
            "public media address validation distinguishes global addresses from shared private ranges");
        check(await Invalid(async () => { await CooperationMedia.ReadAsync("base64://" + Convert.ToBase64String(new byte[CooperationMedia.MaxBytes + 1]), CancellationToken.None); }),
            "a media payload over 4 MiB is rejected before use");
        using (var content = new StreamContent(new NonSeekable(new byte[33])))
            check(await Invalid(async () => { await CooperationMedia.ReadBoundedAsync(content, 32, CancellationToken.None); }),
                "streaming media limits apply even without a declared Content-Length");
        check(await Invalid(async () => { await CooperationMedia.NormalizeAsync(new JsonArray(Media("image", new byte[3 * 1024 * 1024]), Media("image", new byte[2 * 1024 * 1024 + 1])), CancellationToken.None); }),
            "multiple individually valid attachments still obey the 5 MiB aggregate limit");

        await CheckSocialAsync(root, peer, check);
        await CheckDelayedAsync(root, peer, check);
    }

    private static async Task CheckSocialAsync(string root, Peer peer, Action<bool, string> check)
    {
        var previous = Environment.GetEnvironmentVariable("Q_PET_SUITE_ROOT");
        var suite = Path.Combine(root, "media-social-suite");
        var configFile = Path.Combine(suite, "config", "suite.json");
        Directory.CreateDirectory(Path.GetDirectoryName(configFile)!);
        Directory.CreateDirectory(Path.Combine(suite, "state"));
        File.WriteAllText(Path.Combine(suite, "state", "install.json"), "{\"sourceMode\":\"Vendor\"}");
        var config = JsonNode.Parse("""
            {"schemaVersion":1,"qq":{"enabled":false,"botQQ":"90001","ownerQQ":"23456",
            "qpetGroups":[],"astrbotGroups":[],"maibotGroups":[]},
            "model":{"enabled":false,"baseUrl":"http://127.0.0.1:8317/v1","id":"fixture","maxTokens":4096},
            "ports":{"onebot":6700},"onebotToken":"fixture-onebot",
            "cooperation":{"enabled":true,"dialogueAgent":"astrbot","toolAgent":"astrbot","groups":[],
            "bridgeToken":"media-social-fixture-0123456789abcdef","astrbotKeyId":"fixture-key-id"},
            "capabilities":{"vision":{"mode":"inherit"},"stt":{"mode":"inherit"},"tts":{"mode":"inherit"}}}
            """)!.AsObject();
        config["cooperation"]!["astrbotAgentUrl"] = peer.Url;
        config["cooperation"]!["astrbotApiKey"] = ApiKey;
        config["cooperation"]!["bridgeToken"] = BridgeToken;
        config["ports"]!["maiBridge"] = new Uri(peer.Url).Port;
        File.WriteAllText(configFile, config.ToJsonString());
        try
        {
            Environment.SetEnvironmentVariable("Q_PET_SUITE_ROOT", suite);
            await using var social = new SocialEngine(Path.Combine(root, "media-social-pet"));
            void Save()
            {
                File.WriteAllText(configFile, config.ToJsonString());
                social.ApplySuite(configFile);
            }
            var calls = peer.ChatCalls;
            var reply = await social.TalkMediaAsync("", new JsonArray(Media("image", Png)), CancellationToken.None);
            var bubble = social.Bubble();
            check(reply.Route == "cooperation:astrbot" && peer.ChatCalls == calls + 1 &&
                bubble?.Attachments?.Length == 3 && bubble.Attachments.All(a => social.Media(a.Id) is not null) &&
                !bubble.Text.Contains("D:"),
                "desktop attachment entry calls the selected Agent and persists its real media reply in the displayed bubble");

            config["capabilities"]!["vision"]!["mode"] = "disabled"; Save();
            calls = peer.ChatCalls;
            reply = await social.TalkMediaAsync("inspect", new JsonArray(Media("image", Png)), CancellationToken.None);
            check(reply.Route == "cooperation-error" && peer.ChatCalls == calls,
                "desktop entry respects disabled vision instead of silently uploading the selected file");
            config["capabilities"]!["vision"]!["mode"] = "inherit";
            config["capabilities"]!["stt"]!["mode"] = "disabled"; Save();
            reply = await social.TalkMediaAsync("listen", new JsonArray(Media("record", Wav)), CancellationToken.None);
            check(reply.Route == "cooperation-error" && peer.ChatCalls == calls,
                "desktop entry respects disabled speech recognition before reaching the Agent");

            config["cooperation"]!["dialogueAgent"] = "qpet"; Save();
            var rejected = false;
            try { await social.TalkMediaAsync("inspect", new JsonArray(Media("image", Png)), CancellationToken.None); }
            catch (ArgumentException e) { rejected = e.Message.Contains("MaiBot"); }
            check(rejected && peer.ChatCalls == calls, "native Q-PET gives an actionable unsupported-attachment error without dropping the file silently");

            config["cooperation"]!["dialogueAgent"] = "maibot"; Save();
            rejected = false;
            try { await social.TalkMediaAsync("inspect", new JsonArray(Media("file", Encoding.UTF8.GetBytes("fixture"), "file.txt")), CancellationToken.None); }
            catch (ArgumentException e) { rejected = e.Message.Contains("AstrBot"); }
            check(rejected && peer.ChatCalls == calls, "MaiBot desktop entry directs unsupported document input to AstrBot before dispatch");

            reply = await social.TalkMediaAsync("Read the second line of this image", new JsonArray(Media("image", Png)), CancellationToken.None);
            var maiSegments = peer.LastMai?["segments"] as JsonArray;
            check(reply.Route == "cooperation:maibot" && maiSegments?.Count == 2 &&
                maiSegments[0]?["type"]?.ToString() == "text" &&
                maiSegments[0]?["data"]?["text"]?.ToString() == "Read the second line of this image" &&
                maiSegments[1]?["type"]?.ToString() == "image",
                "desktop image captions remain raw message text when the MaiBot host rebuilds its processed message");
        }
        finally { Environment.SetEnvironmentVariable("Q_PET_SUITE_ROOT", previous); }
    }

    private static async Task CheckDelayedAsync(string root, Peer peer, Action<bool, string> check)
    {
        peer.Sse = Events(new { type = "plain", data = "registered", streaming = false }, new { type = "end", data = "" });
        var scope = new CooperationScope("group", "12345", "90001");
        var options = new CooperationOptions { Enabled = true, DialogueAgent = "astrbot", ToolAgent = "astrbot", QqEnabled = true,
            BotQq = "90001", OwnerQq = "23456", Groups = new(StringComparer.Ordinal) { "12345", "12346" }, BridgeToken = BridgeToken,
            MaiPort = new Uri(peer.Url).Port, AstrBotAgentUrl = peer.Url, AstrBotApiKey = ApiKey, AstrBotKeyId = "fixture-key-id" };
        var sent = new List<(CooperationScope Scope, JsonArray Segments)>();
        OutboxResult? nextReceipt = null;
        Task<OutboxResult> Send(CooperationScope target, JsonArray segments, CancellationToken ct)
        {
            sent.Add((target, (JsonArray)segments.DeepClone()));
            if (nextReceipt is not null) { var selected = nextReceipt; nextReceipt = null; return Task.FromResult(selected); }
            if (target.Kind == "desktop" || !segments.Any(s => s?["type"]?.ToString() == "file"))
                return Task.FromResult(new OutboxResult("sent", target.Kind == "desktop" ? null : 7654321));
            var receipts = new List<QqActionReceipt>();
            bool pending = false;
            var suffix = target.Kind == "private" ? "private" : "group";
            void Flush()
            {
                if (pending) receipts.Add(new("send_" + suffix + "_msg", "sent", MessageId: "7654321"));
                pending = false;
            }
            foreach (var segment in segments)
            {
                if (segment?["type"]?.ToString() != "file") { pending = true; continue; }
                Flush();
                receipts.Add(new("upload_" + suffix + "_file", "sent", FileId: "/fixture-file-" + sent.Count + "-" + receipts.Count,
                    Name: segment?["data"]?["name"]?.ToString()));
            }
            Flush();
            return Task.FromResult(new OutboxResult("sent", receipts.Any(r => r.MessageId is not null) ? 7654321 : null, Receipts: receipts));
        }
        var state = Path.Combine(root, "media-bridge");
        using var orchestrator = new CompanionOrchestrator(state, () => options, Send);
        await using var host = new CooperationHost(orchestrator);
        await host.StartAsync(0);
        using var http = new HttpClient(new SocketsHttpHandler { UseProxy = false, AllowAutoRedirect = false }) { BaseAddress = new Uri($"http://127.0.0.1:{host.Port}/") };
        http.DefaultRequestHeaders.Authorization = new AuthenticationHeaderValue("Bearer", BridgeToken);
        var unknown = new CooperationScope("group", "12346", "90001");
        using (var response = await http.PostAsJsonAsync("bridge/v1/astrbot/deliveries", Body(unknown.AstrSessionId, "unknown", new JsonArray(Media("image", Png)))))
            check(response.StatusCode == HttpStatusCode.BadRequest && sent.Count == 0, "a delayed callback cannot grant itself an unregistered scope even when the group is allowed");
        var input = new CooperationIncoming(scope, "register-1", "23456", "Fixture", "register", null, true, false, false, DateTimeOffset.UtcNow);
        var accepted = await orchestrator.SubmitAsync(input, CancellationToken.None);
        check(accepted.Accepted && sent.Count == 1, "trusted ingress registers the real AstrBot session before delayed callbacks can send");
        var delivery = Body(scope.AstrSessionId, "image-1", new JsonArray(Media("image", Png)));
        using (var response = await http.PostAsJsonAsync("bridge/v1/astrbot/deliveries", delivery))
        {
            var receipt = await response.Content.ReadFromJsonAsync<JsonObject>();
            check(response.IsSuccessStatusCode && receipt?["ok"]?.GetValue<bool>() == true && receipt["receipt"]?.GetValue<long>() == 7654321 &&
                sent.Count == 2 && sent.Last().Scope == scope, "delayed media uses its trusted original scope and returns an actual sender receipt");
        }
        using (var response = await http.PostAsJsonAsync("bridge/v1/astrbot/deliveries", delivery))
            check(response.IsSuccessStatusCode && sent.Count == 2, "a repeated delayed media callback returns its prior receipt without sending again");
        using (var response = await http.GetAsync("bridge/v1/astrbot/deliveries/image-1?sessionId=" + scope.AstrSessionId))
        {
            var receipt = await response.Content.ReadFromJsonAsync<JsonObject>();
            check(receipt?["status"]?.ToString() == "sent" && receipt["receipt"]?.GetValue<long>() == 7654321, "delayed receipt lookup returns the durable sent result");
        }
        options = options with { VisionEnabled = false };
        var calls = peer.ChatCalls;
        var rejected = await orchestrator.SubmitAsync(input with { MessageId = "disabled-image", Segments = new JsonArray(Media("image", Png)) }, CancellationToken.None);
        check(!rejected.Accepted && rejected.Status == "disabled" && peer.ChatCalls == calls, "disabled vision prevents image ingress from calling the selected Agent");
        options = options with { VisionEnabled = true, SttEnabled = false };
        rejected = await orchestrator.SubmitAsync(input with { MessageId = "disabled-stt", Segments = new JsonArray(Media("record", Wav)) }, CancellationToken.None);
        check(!rejected.Accepted && rejected.Status == "disabled" && peer.ChatCalls == calls, "disabled STT prevents voice ingress from uploading or running the selected Agent");
        options = options with { SttEnabled = true, TtsEnabled = false };
        using (var response = await http.PostAsJsonAsync("bridge/v1/astrbot/deliveries", Body(scope.AstrSessionId, "disabled-tts", new JsonArray(Media("record", Wav)))))
        {
            var receipt = await response.Content.ReadFromJsonAsync<JsonObject>();
            check(receipt?["status"]?.ToString() == "failed" && sent.Count == 2, "disabled TTS produces a failed delivery receipt without sending audio");
        }
        options = options with { TtsEnabled = true };
        var bad = Body(scope.AstrSessionId, "private-url", new JsonArray(Segment("image", "http://10.0.0.1/private.png")));
        using (var response = await http.PostAsJsonAsync("bridge/v1/astrbot/deliveries", bad))
        {
            var receipt = await response.Content.ReadFromJsonAsync<JsonObject>();
            check(receipt?["status"]?.ToString() == "failed" && sent.Count == 2, "media validation failure records a final failed receipt instead of leaving an unsent message pending");
        }
        using (var response = await http.GetAsync("bridge/v1/astrbot/deliveries/private-url?sessionId=" + scope.AstrSessionId))
        {
            var receipt = await response.Content.ReadFromJsonAsync<JsonObject>();
            check(receipt?["status"]?.ToString() == "failed", "rejected private media retains its final failure for delayed status queries");
        }
        var fileDelivery = Body(scope.AstrSessionId, "qq-file", new JsonArray(Media("file", Encoding.UTF8.GetBytes("file"), "../report.txt")));
        string? fileId;
        using (var response = await http.PostAsJsonAsync("bridge/v1/astrbot/deliveries", fileDelivery))
        {
            var receipt = await response.Content.ReadFromJsonAsync<JsonObject>();
            fileId = receipt?["receipts"]?[0]?["fileId"]?.ToString();
            check(response.IsSuccessStatusCode && receipt?["ok"]?.GetValue<bool>() == true && receipt["receipt"] is null &&
                receipt["receipts"]?[0]?["action"]?.ToString() == "upload_group_file" && !string.IsNullOrEmpty(fileId) &&
                sent.Count == 3 && sent.Last().Scope == scope && sent.Last().Segments[0]?["data"]?["name"]?.ToString() == "report.txt",
                "delayed QQ files retain a real file receipt and sanitized name without fabricating a message id");
        }
        using (var response = await http.PostAsJsonAsync("bridge/v1/astrbot/deliveries", fileDelivery))
        {
            var receipt = await response.Content.ReadFromJsonAsync<JsonObject>();
            check(response.IsSuccessStatusCode && sent.Count == 3 && receipt?["receipts"]?[0]?["fileId"]?.ToString() == fileId,
                "repeated delayed file callbacks return the original file receipt without another send");
        }
        using (var response = await http.GetAsync("bridge/v1/astrbot/deliveries/qq-file?sessionId=" + scope.AstrSessionId))
        {
            var receipt = await response.Content.ReadFromJsonAsync<JsonObject>();
            check(receipt?["status"]?.ToString() == "sent" && receipt["receipt"] is null && receipt["receipts"]?[0]?["fileId"]?.ToString() == fileId,
                "delayed status queries preserve ordinary file evidence independently of QQ message ids");
        }
        var alteredFile = (JsonObject)fileDelivery.DeepClone();
        alteredFile["segments"] = new JsonArray(Media("file", Encoding.UTF8.GetBytes("different bytes"), "report.txt"));
        using (var response = await http.PostAsJsonAsync("bridge/v1/astrbot/deliveries", alteredFile))
            check(response.StatusCode == HttpStatusCode.BadRequest && sent.Count == 3,
                "a delayed file delivery id cannot be reused with different document bytes");
        foreach (var field in new[] { "status", "qqMessageId", "fileId", "qqFileId", "receipt", "receipts", "fileReceipts", "completedActions", "totalActions" })
        {
            var forged = (JsonObject)fileDelivery.DeepClone();
            forged["deliveryId"] = "forged-" + field;
            forged[field] = "claimed-success";
            using var response = await http.PostAsJsonAsync("bridge/v1/astrbot/deliveries", forged);
            check(response.StatusCode == HttpStatusCode.BadRequest && sent.Count == 3,
                "AstrBot cannot supply its own sender receipt field: " + field);
        }

        peer.Sse = Events(new { type = "file", data = @"[FILE]D:\private\report.txt|report.txt" },
            new { type = "attachment_saved", data = new { id = "output-file", type = "file" } }, new { type = "end", data = "" });
        var owner = new CooperationScope("private", "23456", "90001");
        accepted = await orchestrator.SubmitAsync(input with { Scope = owner, MessageId = "private-file-1" }, CancellationToken.None);
        check(accepted.Accepted && accepted.Status == "sent" && sent.Count == 4 && sent.Last().Scope == owner &&
            sent.Last().Segments.Single()?["data"]?["file"]?.ToString() == "base64://" + Convert.ToBase64String(Encoding.UTF8.GetBytes("downloaded report")) &&
            orchestrator.RecentTasks.Any(task => task.Receipts?.Any(receipt => receipt.Action == "upload_private_file" && receipt.FileId is not null) == true),
            "immediate AstrBot file-only output is downloaded and delivered to the bound private conversation with file evidence");
        accepted = await orchestrator.SubmitAsync(input with { Scope = owner, MessageId = "private-file-1" }, CancellationToken.None);
        check(accepted.Accepted && sent.Count == 4, "repeated immediate file ingress does not execute or upload the attachment again");

        options = options with { DialogueAgent = "maibot" };
        await orchestrator.SubmitAsync(input with { MessageId = "mai-file-ingress" }, CancellationToken.None);
        orchestrator.BindScope(new() { ["scope"] = scope.ToJson(), ["streamId"] = "mai-file-stream" });
        var toolBody = new JsonObject { ["streamId"] = "mai-file-stream", ["taskId"] = "file-tool", ["query"] = "generate a fixture document" };
        var tool = await orchestrator.RunAstrToolAsync(toolBody, CancellationToken.None);
        check(tool.Ok && tool.Segments is null && sent.Count == 5 && sent.Last().Scope == scope && sent.Last().Segments[0]?["type"]?.ToString() == "file",
            "MaiBot-to-AstrBot file tools return only after Q-PET confirms the attachment in the original group");
        calls = peer.ChatCalls;
        tool = await orchestrator.RunAstrToolAsync(toolBody, CancellationToken.None);
        check(tool.Ok && sent.Count == 5 && peer.ChatCalls == calls, "replaying an ordinary file tool reuses both its execution and delivery result");
        foreach (var field in new[] { "fileId", "qqFileId", "receipt", "receipts", "fileReceipts", "completedActions", "totalActions" })
        {
            var forged = new JsonObject { ["streamId"] = "mai-file-stream", ["deliveryId"] = "mai-forged-" + field,
                ["segments"] = new JsonArray(Media("file", Encoding.UTF8.GetBytes("fixture"), "report.txt")), [field] = "claimed-success" };
            using var response = await http.PostAsJsonAsync("bridge/v1/deliveries", forged);
            check(response.StatusCode == HttpStatusCode.BadRequest && sent.Count == 5,
                "MaiBot cannot supply its own file receipt field: " + field);
        }
        options = options with { DialogueAgent = "astrbot" };
        var mismatched = new[]
        {
            new OutboxResult("sent", 7654321),
            new OutboxResult("sent", Receipts: new[] { new QqActionReceipt("upload_private_file", "sent", FileId: "wrong-scope") }),
            new OutboxResult("sent", Receipts: new[] { new QqActionReceipt("upload_group_file", "sent") }),
            new OutboxResult("sent", Receipts: new[] { new QqActionReceipt("send_group_msg", "sent", MessageId: "7654321") })
        };
        for (var i = 0; i < mismatched.Length; i++)
        {
            nextReceipt = mismatched[i];
            var body = Body(scope.AstrSessionId, "bad-file-receipt-" + i, new JsonArray(Media("file", Encoding.UTF8.GetBytes("file"), "report.txt")));
            var result = await orchestrator.AcceptAstrReplyAsync(body, CancellationToken.None);
            var count = sent.Count;
            var replay = await orchestrator.AcceptAstrReplyAsync(body, CancellationToken.None);
            check(result.Status == "uncertain" && replay.Status == "uncertain" && sent.Count == count,
                "missing or mismatched file evidence stays uncertain without replay: " + i);
        }
        nextReceipt = new("sent", Receipts: new[] { new QqActionReceipt("upload_group_file", "sent", FileId: "only-file") });
        var incomplete = await orchestrator.AcceptAstrReplyAsync(Body(scope.AstrSessionId, "missing-text-receipt", new JsonArray(
            new JsonObject { ["type"] = "text", ["data"] = new JsonObject { ["text"] = "caption" } },
            Media("file", Encoding.UTF8.GetBytes("file"), "report.txt"))), CancellationToken.None);
        check(incomplete.Status == "uncertain", "a mixed message is not sent unless both its text and file actions have matching receipts");
        var beforeRestart = sent.Count;
        using (var restored = new CompanionOrchestrator(state, () => options, Send))
        {
            var receipt = await restored.AcceptAstrReplyAsync(fileDelivery, CancellationToken.None);
            var queried = restored.AstrDeliveryStatus(scope.AstrSessionId, "qq-file");
            check(receipt.Status == "sent" && receipt.QqMessageId is null && receipt.Receipts?.Single().FileId == fileId &&
                queried.Receipts?.Single().FileId == fileId && sent.Count == beforeRestart,
                "ordinary file acknowledgements survive restart and retain deduplication without a QQ message id");
            var uncertain = restored.AstrDeliveryStatus(scope.AstrSessionId, "bad-file-receipt-0");
            check(uncertain.Status == "uncertain", "unconfirmed ordinary file deliveries remain terminal across restart");
        }
        options = options with { Groups = [] };
        using (var response = await http.PostAsJsonAsync("bridge/v1/astrbot/deliveries", delivery))
            check(response.StatusCode == HttpStatusCode.BadRequest && sent.Count == beforeRestart, "revoked scope permission is rechecked even for a previously completed delayed delivery");
        using (var response = await http.PostAsJsonAsync("bridge/v1/astrbot/deliveries", fileDelivery))
            check(response.StatusCode == HttpStatusCode.BadRequest && sent.Count == beforeRestart, "revoked scope permission also blocks repeated ordinary file callbacks");
    }

    private sealed class NonSeekable(byte[] bytes) : MemoryStream(bytes)
    {
        public override bool CanSeek => false;
        public override long Length => throw new NotSupportedException();
    }

    private sealed class Peer : IAsyncDisposable
    {
        private readonly WebApplication app;
        internal string Url { get; }
        internal string Sse;
        internal int ChatCalls;
        internal int AuthFailures;
        internal JsonObject? LastChat;
        internal JsonObject? LastMai;
        internal List<(string Name, string ContentType, byte[] Bytes)> Uploads = [];
        internal ConcurrentBag<string> Downloads = [];
        private Peer(WebApplication app, string url, string sse) { this.app = app; Url = url; Sse = sse; }
        internal static async Task<Peer> OpenAsync(string sse)
        {
            var builder = WebApplication.CreateSlimBuilder();
            builder.Logging.ClearProviders();
            builder.WebHost.ConfigureKestrel(s => s.Listen(IPAddress.Loopback, 0));
            var app = builder.Build();
            Peer? peer = null;
            app.Use(async (context, next) =>
            {
                var expected = context.Request.Path.StartsWithSegments("/bridge") ? BridgeToken : ApiKey;
                if (context.Request.Headers.Authorization != "Bearer " + expected)
                { Interlocked.Increment(ref peer!.AuthFailures); context.Response.StatusCode = 401; return; }
                await next(context);
            });
            app.MapPost("/api/v1/file", async (HttpContext context) =>
            {
                var form = await context.Request.ReadFormAsync();
                var file = form.Files.Single();
                if (file.Name != "file") throw new InvalidDataException("Wrong multipart field.");
                await using var stream = file.OpenReadStream();
                using var bytes = new MemoryStream(); await stream.CopyToAsync(bytes);
                peer!.Uploads.Add((file.FileName, file.ContentType, bytes.ToArray()));
                return Results.Json(new { status = "ok", data = new { attachment_id = "uploaded-" + peer.Uploads.Count } });
            });
            app.MapGet("/api/v1/file", (string attachment_id) =>
            {
                peer!.Downloads.Add(attachment_id);
                return attachment_id switch
                {
                    "output-image" => Results.Bytes(Png, "image/png", "image.png"),
                    "output-record" => Results.Bytes(Wav, "audio/wav", "record.wav"),
                    "output-file" => Results.Bytes(Encoding.UTF8.GetBytes("downloaded report"), "text/plain", "report.txt"),
                    _ => Results.NotFound()
                };
            });
            app.MapPost("/api/v1/chat", async (HttpContext context, JsonObject body) =>
            {
                Interlocked.Increment(ref peer!.ChatCalls); peer.LastChat = body;
                context.Response.ContentType = "text/event-stream";
                var payload = peer.Sse;
                await context.Response.WriteAsync(payload[..17]); await context.Response.Body.FlushAsync();
                await context.Response.WriteAsync(payload[17..]);
            });
            app.MapPost("/bridge/v1/events", (JsonObject body) =>
            {
                peer!.LastMai = body;
                return Results.Json(new { accepted = true });
            });
            app.MapPost("/api/v1/chat/sessions/{session}/stop", () => Results.Json(new { status = "ok" }));
            await app.StartAsync();
            var url = app.Services.GetRequiredService<IServer>().Features.Get<IServerAddressesFeature>()!.Addresses.Single();
            peer = new(app, url.TrimEnd('/') + "/", sse);
            return peer;
        }
        public async ValueTask DisposeAsync() { await app.StopAsync(); await app.DisposeAsync(); }
    }
}
