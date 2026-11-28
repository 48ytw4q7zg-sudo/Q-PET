using System.Net;
using System.Net.Sockets;
using System.Text;
using System.Text.Json;
using QPet.Core;
using QPet.Social;

string testParent = Path.GetFullPath(Path.Combine(Environment.CurrentDirectory, ".test-work"));
string root = Path.Combine(testParent, "QPetCoreTests-" + Guid.NewGuid().ToString("N"));
Directory.CreateDirectory(root);
int assertions = 0;
void Check(bool passes, string note)
{
    if (!passes)
        throw new Exception(note);
    assertions++;
    Console.WriteLine($"PASS {note}");
}

try
{
    var now = DateTimeOffset.Now;
    var date = DateOnly.FromDateTime(now.DateTime);
    var settings = new PetSettings();
    Check(!settings.AllowsSpeech(new(14, 0)), "voice starts disabled");
    Check(PetSettings.InQuietHours(new(23, 0), new(22, 0), new(8, 0)) &&
        PetSettings.InQuietHours(new(7, 59), new(22, 0), new(8, 0)) &&
        !PetSettings.InQuietHours(new(8, 0), new(22, 0), new(8, 0)), "quiet hours straddle midnight");
    Check(!PetSettings.InQuietHours(new(9, 0), new(9, 0), new(9, 0)), "equal quiet times mean disabled interval");

    var growth = new PetGrowth();
    growth = growth.Apply(CareAction.Pat, now).Growth;
    Check(growth.Experience == 2 && !growth.Apply(CareAction.Pat, now.AddSeconds(3)).Accepted, "pat awards XP with cooldown");
    for (int i = 0; i < 3; i++)
        growth = growth.Apply(CareAction.Feed, now).Growth;
    Check(growth.Feeds == 3 && !growth.Apply(CareAction.Feed, now).Accepted, "feed limit per local day");
    var checkIn = growth.Apply(CareAction.CheckIn, now);
    Check(checkIn.Growth.LastCheckIn == date && !checkIn.Growth.Apply(CareAction.CheckIn, now).Accepted, "check-in is idempotent per day");
    growth = checkIn.Growth.Apply(CareAction.CheckIn, now.AddDays(1)).Growth
        .Apply(CareAction.CheckIn, now.AddDays(2)).Growth
        .Apply(CareAction.CheckIn, now.AddDays(5)).Growth;
    Check(growth.BestStreak == 3 && growth.Streak == 1 && growth.Achievements[2].Unlocked, "streak achievement survives a later missed day");
    Check(growth.Diary.Length == 8 && growth.Diary[0].Action == CareAction.CheckIn, "growth timeline retains ordered care records");
    var storage = new PetStore(Path.Combine(root, "state"));
    storage.Save(new(settings with { Theme = "light" }, growth));
    var restored = new PetStore(Path.Combine(root, "state")).Load();
    Check(restored.Settings.Theme == "light" && restored.Growth.BestStreak == 3 && restored.Growth.Diary.Length == 8,
        "settings and growth reload from disk");
    string state = Path.Combine(root, "state", "pet-state.json");
    File.WriteAllText(state, "{broken");
    var broken = new PetStore(Path.Combine(root, "state"));
    broken.Load();
    try { broken.Save(PetData.Default); }
    catch (IOException) { }
    Check(broken.LoadNotice is not null && File.ReadAllText(state) == "{broken", "malformed existing state is preserved");

    Check(BillingClient.TryGetEndpoint("http://127.0.0.1:3020/usage", out _) &&
        BillingClient.TryGetEndpoint("http://[::1]:3020/usage", out _), "proxy accepts IPv4 and IPv6 loopback");
    Check(new[] { "https://example.com", "http://127.0.0.1.example.com", "http://user@example.com",
        "http://user@127.0.0.1:3030/usage", "http://127.0.0.1:3030/?key=no",
        "file:///C:/data.json" }.All(s => !BillingClient.TryGetEndpoint(s, out _)),
        "proxy rejects non-loopback, credential-bearing and non-HTTP URLs");
    using var client = new BillingClient();
    string response = """{"currency":"CNY","balance":4.5,"spentToday":1.2,"lastTurnCost":0.07,"lastTurnTokens":900}""";
    var bill = await ProbeHttp(client, "200 OK", response);
    Check(bill is { Balance: 4.5m, SpentToday: 1.2m, LastTurnCost: .07m, LastTurnTokens: 900 } &&
        bill.Mood(5) == "余额偏低", "real loopback HTTP round trip and balance threshold");
    var dshBill = await ProbeHttp(client, "200 OK",
        """{"ok":true,"balances":[{"currency":"USD","totalBalance":"2.70"},{"currency":"CNY","totalBalance":"19.31"}]}""");
    Check(dshBill is { Currency: "CNY", Balance: 19.31m, SpentToday: null, LastTurnCost: null },
        "DSH balance proxy prefers CNY and leaves absent daily/turn amounts blank");
    await ExpectedHttpError(() => ProbeHttp(client, "302 Found", "{}",
        "Location: https://example.com/\r\n"), typeof(HttpRequestException), "HTTP redirects rejected");
    await ExpectedHttpError(() => ProbeHttp(client, "200 OK", "{}" + new string(' ', 17 * 1024)),
        typeof(InvalidDataException), "oversized billing response rejected");
    await ExpectedHttpError(() => ProbeHttp(client, "200 OK", """{"currency":"CNY","spentToday":-20}"""),
        typeof(InvalidDataException), "invalid billing amount rejected");

    var logs = Path.Combine(root, "sessions");
    var day = Path.Combine(logs, now.ToString("yyyy/MM/dd", System.Globalization.CultureInfo.InvariantCulture));
    Directory.CreateDirectory(day);
    string log = Path.Combine(day, "rollout-fixture.jsonl");
    string second = Path.Combine(day, "rollout-second.jsonl");
    string Event(object payload, string type = "event_msg") =>
        JsonSerializer.Serialize(new { timestamp = DateTimeOffset.Now, type, payload });
    void Append(string path, object payload, string type = "event_msg") =>
        File.AppendAllText(path, Event(payload, type) + "\n");
    Append(log, new { type = "task_started", turn_id = "turn1" });
    await using var monitor = new CodexMonitor(logs);
    await Wait(() => monitor.Current.Phase == AgentPhase.Working, "initial session read");
    Check(monitor.Current.Phase == AgentPhase.Working && monitor.Current.SourceAvailable, "initial rollout discovered");

    var call = Event(new { type = "function_call", call_id = "call1", name = "tools.exec_command", arguments = "ignored" }, "response_item");
    File.AppendAllText(log, call[..40]);
    await Task.Delay(900);
    Check(monitor.Current.ActiveTools == 0, "partial JSONL event does not change state");
    File.AppendAllText(log, call[40..] + "\n");
    await Wait(() => monitor.Current.Tool == "exec_command", "tool call");
    Check(monitor.Current.ActiveTools == 1, "completed append ingested once");
    Append(log, new { type = "request_user_input", call_id = "approval1", questions = "ignored" });
    Append(second, new { type = "task_started", turn_id = "turn2" });
    await Wait(() => monitor.Current.Phase == AgentPhase.Waiting && monitor.Current.ActiveSessions == 2, "parallel turn/wait");
    Check(monitor.Current.Phase == AgentPhase.Waiting, "waiting has priority across active sessions");
    Append(log, new { type = "approval_resolved", call_id = "approval1" });
    Append(log, new { type = "exec_command_end", call_id = "call1", exit_code = 1 });
    await Wait(() => monitor.Current.Phase == AgentPhase.Working && monitor.Current.ToolFailed, "tool failure with task alive");
    Check(monitor.Current.ActiveTools == 0, "tool failure leaves turn in work and clears in-flight call");
    object Tokens(int total, int last) => new { type = "token_count", info = new {
        total_token_usage = new { total_tokens = total }, last_token_usage = new { total_tokens = last } } };
    Append(log, Tokens(110, 110));
    Append(log, Tokens(160, 50));
    Append(log, Tokens(160, 50));
    Append(log, new { type = "task_complete", turn_id = "turn1" });
    Append(second, new { type = "turn_aborted", turn_id = "turn2" });
    await Wait(() => monitor.Current.Phase == AgentPhase.Failed, "turn failure");
    Check(monitor.Current.TodayTokens == 160 && monitor.Current.ActiveSessions == 0,
        "cumulative token reports deduplicate and all work ends");
    Append(log, new { type = "task_started", turn_id = "turn3" });
    Append(log, Tokens(190, 30));
    Append(log, new { type = "task_complete", turn_id = "turn3" });
    await Wait(() => monitor.Current.TerminalPhase == AgentPhase.Completed && monitor.Current.TurnTokens == 30, "fresh completion");
    Check(monitor.Current.TurnTokens == 30 && monitor.Current.TodayTokens == 190, "new turn counts a separate token interval");

    if (args.Length > 0)
    {
        var cubism = CubismPackage.Load(Path.Combine(args[0], "live2dcubismcore.min.js"),
            Path.Combine(args[0], "Hiyori.model3.json"));
        Check(cubism.Resources.Count >= 16 && cubism.Resources.ContainsKey(CubismPackage.ModelRoute), "official sample passes local Cubism asset validation");
    }
    string fake = Path.Combine(root, "blocked-model");
    Directory.CreateDirectory(fake);
    File.WriteAllText(Path.Combine(fake, "live2dcubismcore.min.js"), "// resource-only fixture");
    File.WriteAllText(Path.Combine(fake, "test.model3.json"), """{"Version":3,"FileReferences":{"Moc":"../outside.moc3","Textures":["x.png"]}}""");
    bool denied = false;
    try { CubismPackage.Load(Path.Combine(fake, "live2dcubismcore.min.js"), Path.Combine(fake, "test.model3.json")); }
    catch (InvalidDataException) { denied = true; }
    Check(denied, "Cubism model cannot reference a file outside its own folder");
    var cards = new CompanionMemory(Path.Combine(root,"memory-suite"));
    var dummy = new string('a',24);
    var sensitiveShapes = new[]{"sk-"+dummy,"ghp_"+dummy,"github_pat_"+dummy,"AKIA"+new string('Z',16),
        "eyJ"+dummy+"."+dummy+"."+dummy,"Bearer "+dummy};
    Check(sensitiveShapes.All(s=>CompanionMemory.Sanitize("我的"+s+"在这")=="[敏感内容已省略]"),
        "credential shapes adjoining Chinese are masked");
    Check(CompanionMemory.Sanitize("我喜欢简短的 sk-绘本")=="我喜欢简短的 sk-绘本","ordinary Chinese and short model-like names survive");
    cards.Record("group:a","1","群友","我喜欢蓝尾鲸",false,now,true);
    var initial = cards.Snapshot("group:a",now).Card.Single();
    var decayed = cards.Snapshot("group:a",now.AddDays(5)).Card.Single();
    Check(decayed.Score < initial.Score && initial.SourceId=="1", "active memory decays without source or revision loss");
    Check(cards.Snapshot("group:b",now).Card.Count==0,"memory scopes stay isolated");
    Check(cards.Snapshot("group:a",now.AddDays(180)).Card.Count==0,"expired card never enters a later prompt on read alone");
    var retained=Directory.EnumerateFiles(Path.Combine(root,"memory-suite","memory","archive"),"*.json",SearchOption.AllDirectories).Count();
    Check(retained==1&&!cards.Record("group:a","1","群友","我喜欢蓝尾鲸",false,now.AddDays(181),true),"full archive survives forgetting and replay is deduplicated");
    using var loopback=new HttpClient(new SocketsHttpHandler{UseProxy=false,AllowAutoRedirect=false});
    foreach(var backend in new[]{"pi","codex"})
    {
        int generated=0;
        await using var turn=await AgentRelay.OpenAsync(backend,"glm-5.4","scoped-test",(_,_)=>{
            generated++;return Task.FromResult(new ProviderReply("fixture reply",11,4,3,2));
        },CancellationToken.None);
        async Task<(HttpStatusCode Code,string Text)> Post(string user,string model,string? key,bool browser=false)
        {
            var messages=new[]{new{role="user",content=user}};
            object body=backend=="pi"?(object)new{model,messages,stream=false}:new{model,input=messages,stream=false};
            using var req=new HttpRequestMessage(HttpMethod.Post,turn.Url+(backend=="pi"?"/v1/messages":"/v1/responses"));
            if(key is not null)req.Headers.Add("Authorization","Bearer "+key);
            if(browser)req.Headers.Add("Origin",turn.Url);
            req.Content=new StringContent(JsonSerializer.Serialize(body),Encoding.UTF8,"application/json");
            using var res=await loopback.SendAsync(req);
            return(res.StatusCode,await res.Content.ReadAsStringAsync());
        }
        Check((await Post("scoped-test","glm-5.4",null)).Code==HttpStatusCode.Forbidden &&
            (await Post("scoped-test","glm-5.4",turn.Ticket,true)).Code==HttpStatusCode.Forbidden,backend+" relay denies missing ticket and browser origins");
        Check((await Post("other scope","glm-5.4",turn.Ticket)).Code==HttpStatusCode.BadRequest &&
            (await Post("scoped-test","other-model",turn.Ticket)).Code==HttpStatusCode.BadRequest && generated==0,backend+" relay rejects different scope or model before inference");
        var accepted=await Post("scoped-test","glm-5.4",turn.Ticket);
        using var result=JsonDocument.Parse(accepted.Text);
        Check(accepted.Code==HttpStatusCode.OK && accepted.Text.Contains("fixture reply") && result.RootElement.GetProperty("usage").GetProperty("output_tokens").GetInt32()==4,
            backend+" relay returns text and reported usage");
        Check((await Post("scoped-test","glm-5.4",turn.Ticket)).Code==HttpStatusCode.Conflict && generated==1,
            backend+" ticket allows precisely one model request");
    }
    Console.WriteLine($"PASS {assertions} assertions");
}
finally
{
    if (Path.GetFullPath(root).StartsWith(testParent + Path.DirectorySeparatorChar, StringComparison.OrdinalIgnoreCase) &&
        (File.GetAttributes(testParent) & FileAttributes.ReparsePoint) == 0 &&
        (File.GetAttributes(root) & FileAttributes.ReparsePoint) == 0)
        Directory.Delete(root, recursive: true);
}

async Task ExpectedHttpError(Func<Task<BillingSnapshot>> work, Type type, string note)
{
    bool expected = false;
    try { await work(); }
    catch (Exception e) when (e.GetType() == type) { expected = true; }
    Check(expected, note);
}

static async Task Wait(Func<bool> condition, string label)
{
    using var limit = new CancellationTokenSource(TimeSpan.FromSeconds(9));
    try
    {
        while (!condition())
            await Task.Delay(75, limit.Token);
    }
    catch (OperationCanceledException) { throw new Exception("Timed out awaiting " + label); }
}

static async Task<BillingSnapshot> ProbeHttp(BillingClient client, string status, string body, string additionalHeaders = "")
{
    using var listener = new TcpListener(IPAddress.Loopback, 0);
    using var limit = new CancellationTokenSource(TimeSpan.FromSeconds(5));
    listener.Start();
    int port = ((IPEndPoint)listener.LocalEndpoint).Port;
    var server = Task.Run(async () =>
    {
        using var connection = await listener.AcceptTcpClientAsync(limit.Token);
        await using var stream = connection.GetStream();
        using var reader = new StreamReader(stream, leaveOpen: true);
        while (!string.IsNullOrEmpty(await reader.ReadLineAsync(limit.Token))) { }
        byte[] content = Encoding.UTF8.GetBytes(body);
        byte[] headers = Encoding.ASCII.GetBytes($"HTTP/1.1 {status}\r\nContent-Type: application/json\r\n" +
            $"Content-Length: {content.Length}\r\nConnection: close\r\n{additionalHeaders}\r\n");
        await stream.WriteAsync(headers, limit.Token);
        await stream.WriteAsync(content, limit.Token);
    }, limit.Token);
    try { return await client.FetchAsync($"http://127.0.0.1:{port}/usage", limit.Token); }
    finally { await server; }
}
