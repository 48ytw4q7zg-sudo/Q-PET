using System.Net;
using System.Net.Sockets;
using System.Security.Cryptography;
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
    if (args is ["--switch-persistence-only"])
    {
        await SwitchPersistenceChecks.RunAsync(root, Check);
        Console.WriteLine($"CC Switch persistence checks passed: {assertions} assertions.");
        return;
    }
    if (args is ["--settings-preservation-only"])
    {
        await SettingsPreservationChecks.RunAsync(root, Check);
        Console.WriteLine($"Settings preservation checks passed: {assertions} assertions.");
        return;
    }
    if (args is ["--upstream-review-only"])
    {
        await UpstreamReviewChecks.RunAsync(root, Check);
        Console.WriteLine($"Upstream review checks passed: {assertions} assertions.");
        return;
    }
    if (args is ["--suite-home-only"])
    {
        await SuiteHomeBindingChecks.RunAsync(root, Check);
        Console.WriteLine($"Suite home/data binding checks passed: {assertions} assertions.");
        return;
    }
    await SettingsPreservationChecks.RunAsync(root, Check);
    ProgramLeaseChecks.Run(root, Check);
    await SwitchPersistenceChecks.RunAsync(root, Check);
    ProviderChecks.Run(Check);
    QqCredentialChecks.Run(root,Check);
    await LocalModelChecks.RunAsync(root,Check);
    await SuiteChecks.RunAsync(root,Check);
    await SuiteHomeBindingChecks.RunAsync(root,Check);
    await UpstreamChecks.RunAsync(root,Check);
    await UpstreamReviewChecks.RunAsync(root,Check);
    await LocalUpstreamUpdateChecks.RunAsync(root,Check);
    await QqBridgeChecks.RunAsync(Check);
    await QqFileChecks.RunAsync(root,Check);
    await CooperationChecks.RunAsync(root,Check);
    await AstrBotNativeEventChecks.RunAsync(root,Check);
    await MediaChecks.RunAsync(root,Check);
    await CooperationMemoryChecks.RunAsync(root,Check);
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

    var legacyDirectory = Path.Combine(root, "legacy-state");
    Directory.CreateDirectory(legacyDirectory);
    string legacyPath = Path.Combine(legacyDirectory, "pet-state.json");
    string legacyText = """
        {"settings":{"theme":"light","futureSetting":{"value":2}},
         "growth":{"experience":1,"futureGrowth":["x"]},
         "futureRoot":{"keep":true}}
        """;
    File.WriteAllText(legacyPath, legacyText);
    byte[] legacyBytes = Encoding.UTF8.GetBytes(legacyText);
    var legacyStore = new PetStore(legacyDirectory);
    var legacyData = legacyStore.Load();
    legacyStore.Save(legacyData);
    string legacyHash = Convert.ToHexString(SHA256.HashData(legacyBytes)).ToLowerInvariant();
    string legacyBackup = legacyPath + ".legacy-" + legacyHash[..16] + ".bak";
    Check(File.ReadAllBytes(legacyBackup).AsSpan().SequenceEqual(legacyBytes),
        "first write of a legacy save creates a byte-identical, content-addressed migration backup");
    using (var migrated = JsonDocument.Parse(File.ReadAllBytes(legacyPath)))
    {
        var rootData = migrated.RootElement;
        Check(rootData.GetProperty("schemaVersion").GetInt32() == 1 &&
            rootData.GetProperty("futureRoot").GetProperty("keep").GetBoolean() &&
            rootData.GetProperty("settings").GetProperty("futureSetting").GetProperty("value").GetInt32() == 2 &&
            rootData.GetProperty("growth").GetProperty("futureGrowth")[0].GetString() == "x",
            "legacy save gains schema marker without losing unknown root or nested fields");
    }

    // A pre-existing backup at the content-addressed path must never be
    // overwritten or trusted unless it is byte-identical to the source save.
    var conflictDirectory = Path.Combine(root, "legacy-backup-conflict");
    Directory.CreateDirectory(conflictDirectory);
    string conflictPath = Path.Combine(conflictDirectory, "pet-state.json");
    const string conflictLegacyText = """{"settings":{"theme":"light"},"growth":{"experience":7}}""";
    byte[] conflictLegacyBytes = Encoding.UTF8.GetBytes(conflictLegacyText);
    File.WriteAllBytes(conflictPath, conflictLegacyBytes);
    string conflictHash = Convert.ToHexString(SHA256.HashData(conflictLegacyBytes)).ToLowerInvariant();
    string conflictingBackup = conflictPath + ".legacy-" + conflictHash[..16] + ".bak";
    byte[] conflictingBackupBytes = Encoding.UTF8.GetBytes("not the original save");
    File.WriteAllBytes(conflictingBackup, conflictingBackupBytes);
    var conflictStore = new PetStore(conflictDirectory);
    var conflictData = conflictStore.Load();
    bool backupConflictRejected = false;
    try { conflictStore.Save(conflictData); }
    catch (IOException) { backupConflictRejected = true; }
    Check(backupConflictRejected &&
        File.ReadAllBytes(conflictPath).AsSpan().SequenceEqual(conflictLegacyBytes) &&
        File.ReadAllBytes(conflictingBackup).AsSpan().SequenceEqual(conflictingBackupBytes),
        "a mismatched pre-existing migration backup blocks overwrite and preserves both files");

    string unsupportedPath = Path.Combine(root, "unsupported-state", "pet-state.json");
    Directory.CreateDirectory(Path.GetDirectoryName(unsupportedPath)!);
    const string unsupportedText = """{"schemaVersion":99,"settings":{},"growth":{}}""";
    File.WriteAllText(unsupportedPath, unsupportedText);
    var unsupported = new PetStore(Path.GetDirectoryName(unsupportedPath)!);
    unsupported.Load();
    try { unsupported.Save(PetData.Default); }
    catch (IOException) { }
    Check(unsupported.LoadNotice is not null && File.ReadAllText(unsupportedPath) == unsupportedText,
        "unknown save schema is refused and preserved instead of being downgraded");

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
        const string selectedModel="step-5-preview";
        string Body(string user="scoped-test",string model=selectedModel)
        {
            var messages=new[]{new{role="user",content=user}};
            object body=backend=="pi"?(object)new{model,messages,stream=false}:new{model,input=messages,stream=false};
            return JsonSerializer.Serialize(body);
        }
        async Task<(HttpStatusCode Code,string Text)> Post(AgentRelay relay,string body,string? key,bool browser=false,CancellationToken ct=default)
        {
            using var req=new HttpRequestMessage(HttpMethod.Post,relay.Url+(backend=="pi"?"/v1/messages":"/v1/responses"));
            if(key is not null)req.Headers.Add("Authorization","Bearer "+key);
            if(browser)req.Headers.Add("Origin",relay.Url);
            req.Content=new StringContent(body,Encoding.UTF8,"application/json");
            using var res=await loopback.SendAsync(req,ct);
            return(res.StatusCode,await res.Content.ReadAsStringAsync(ct));
        }
        int generated=0;
        await using var turn=await AgentRelay.OpenAsync(backend,selectedModel,"scoped-test",(_,_)=>{
            generated++;return Task.FromResult(new ProviderReply("fixture reply",11,4,3,2));
        },CancellationToken.None);
        Check((await Post(turn,Body(),null)).Code==HttpStatusCode.Forbidden &&
            (await Post(turn,Body(),turn.Ticket,true)).Code==HttpStatusCode.Forbidden,backend+" relay denies missing ticket and browser origins");
        Check((await Post(turn,"{",turn.Ticket)).Code==HttpStatusCode.BadRequest &&
            turn.Stage=="Agent 请求 JSON 格式无效",backend+" malformed JSON has a specific 400 error");
        Check((await Post(turn,"[]",turn.Ticket)).Code==HttpStatusCode.BadRequest &&
            (await Post(turn,"{\"model\":7}",turn.Ticket)).Code==HttpStatusCode.BadRequest && generated==0,
            backend+" invalid request shapes do not consume inference");
        Check((await Post(turn,Body("other scope"),turn.Ticket)).Code==HttpStatusCode.BadRequest &&
            turn.Stage=="Agent 输入与本轮聊天范围不符",backend+" relay rejects a different scope before inference");
        Check((await Post(turn,Body(model:"other-model"),turn.Ticket)).Code==HttpStatusCode.BadRequest &&
            turn.Stage=="Agent 请求模型与本轮所选模型不符" && generated==0,backend+" relay rejects a different model without consuming its ticket");
        var accepted=await Post(turn,Body(),turn.Ticket);
        using var result=JsonDocument.Parse(accepted.Text);
        Check(accepted.Code==HttpStatusCode.OK && accepted.Text.Contains("fixture reply") &&
            result.RootElement.GetProperty("model").GetString()==selectedModel && result.RootElement.GetProperty("usage").GetProperty("output_tokens").GetInt32()==4,
            backend+" relay returns text, the selected model and reported usage");
        Check((await Post(turn,Body(),turn.Ticket)).Code==HttpStatusCode.OK && generated==1 && turn.Answered && turn.Stage=="本机代理已回复",
            backend+" valid retries reuse the result from precisely one model request");
        Check((await Post(turn,Body("other scope"),turn.Ticket)).Code==HttpStatusCode.BadRequest &&
            (await Post(turn,Body(),null)).Code==HttpStatusCode.Forbidden && turn.Stage=="本机代理已回复" && generated==1,
            backend+" unrelated rejected requests cannot overwrite a successful turn");

        int concurrentCalls=0;
        var entered=new TaskCompletionSource(TaskCreationOptions.RunContinuationsAsynchronously);
        var release=new TaskCompletionSource<ProviderReply>(TaskCreationOptions.RunContinuationsAsynchronously);
        await using var concurrent=await AgentRelay.OpenAsync(backend,selectedModel,"scoped-test",async(_,ct)=>{
            Interlocked.Increment(ref concurrentCalls);entered.TrySetResult();return await release.Task.WaitAsync(ct);
        },CancellationToken.None);
        var requests=Enumerable.Range(0,4).Select(_=>Post(concurrent,Body(),concurrent.Ticket)).ToArray();
        await entered.Task.WaitAsync(TimeSpan.FromSeconds(5));
        release.SetResult(new ProviderReply("shared reply",11,4,0,0));
        var responses=await Task.WhenAll(requests).WaitAsync(TimeSpan.FromSeconds(5));
        Check(concurrentCalls==1 && responses.All(r=>r.Code==HttpStatusCode.OK && r.Text.Contains("shared reply")),
            backend+" concurrent valid requests share exactly one inference");

        int failedCalls=0;
        await using var failed=await AgentRelay.OpenAsync(backend,selectedModel,"scoped-test",(_,_)=>{
            Interlocked.Increment(ref failedCalls);
            return Task.FromException<ProviderReply>(new HttpRequestException("private provider detail",null,HttpStatusCode.ServiceUnavailable));
        },CancellationToken.None);
        var failure=await Post(failed,Body(),failed.Ticket);
        var failureStage=failed.Stage;
        Check(failure.Code==HttpStatusCode.BadGateway && failureStage=="本机代理请求失败（HTTP 503）" && !failed.Answered,
            backend+" an upstream failure keeps its actual HTTP cause without private error text");
        Check((await Post(failed,Body(),failed.Ticket)).Code==HttpStatusCode.BadGateway &&
            (await Post(failed,Body(model:"other-model"),failed.Ticket)).Code==HttpStatusCode.BadRequest &&
            (await Post(failed,"{",failed.Ticket)).Code==HttpStatusCode.BadRequest && failedCalls==1 && failed.Stage==failureStage,
            backend+" retries and invalid requests preserve the cached failure instead of reporting a model mismatch");

        int emptyCalls=0;
        await using var empty=await AgentRelay.OpenAsync(backend,selectedModel,"scoped-test",(_,_)=>{
            Interlocked.Increment(ref emptyCalls);return Task.FromResult(new ProviderReply(" ",null,null,0,0));
        },CancellationToken.None);
        Check((await Post(empty,Body(),empty.Ticket)).Code==HttpStatusCode.BadGateway &&
            (await Post(empty,Body(),empty.Ticket)).Code==HttpStatusCode.BadGateway && emptyCalls==1 && empty.Stage=="本机代理返回空回复",
            backend+" empty upstream replies remain a cached, accurately described failure");

        int truncatedCalls=0;
        const string truncatedStatus="模型达到输出上限，未完成最终回复";
        await using var truncated=await AgentRelay.OpenAsync(backend,selectedModel,"scoped-test",(_,_)=>{
            Interlocked.Increment(ref truncatedCalls);
            return Task.FromException<ProviderReply>(new ProviderFailureException(truncatedStatus));
        },CancellationToken.None);
        Check((await Post(truncated,Body(),truncated.Ticket)).Code==HttpStatusCode.BadGateway &&
            (await Post(truncated,Body(),truncated.Ticket)).Code==HttpStatusCode.BadGateway && truncatedCalls==1 && truncated.Stage==truncatedStatus,
            backend+" safe provider termination diagnoses survive retries unchanged");

        int disconnectCalls=0;
        var disconnectEntered=new TaskCompletionSource(TaskCreationOptions.RunContinuationsAsynchronously);
        var finish=new TaskCompletionSource<ProviderReply>(TaskCreationOptions.RunContinuationsAsynchronously);
        CancellationToken inferenceToken=default;
        await using var disconnect=await AgentRelay.OpenAsync(backend,selectedModel,"scoped-test",async(_,ct)=>{
            Interlocked.Increment(ref disconnectCalls);inferenceToken=ct;disconnectEntered.TrySetResult();return await finish.Task.WaitAsync(ct);
        },CancellationToken.None);
        using var disconnectedRequest=new CancellationTokenSource();
        var abandoned=Post(disconnect,Body(),disconnect.Ticket,ct:disconnectedRequest.Token);
        await disconnectEntered.Task.WaitAsync(TimeSpan.FromSeconds(5));
        disconnectedRequest.Cancel();
        bool requestCancelled=false;
        try{await abandoned;}catch(OperationCanceledException){requestCancelled=true;}
        Check(requestCancelled && !inferenceToken.IsCancellationRequested,backend+" a disconnected request does not cancel its turn's inference");
        var retry=Post(disconnect,Body(),disconnect.Ticket);
        finish.SetResult(new ProviderReply("retry reply",11,4,0,0));
        var recovered=await retry.WaitAsync(TimeSpan.FromSeconds(5));
        Check(recovered.Code==HttpStatusCode.OK && recovered.Text.Contains("retry reply") && disconnectCalls==1 && disconnect.Answered,
            backend+" a reconnect receives the original inference result without generating twice");

        using var turnLifetime=new CancellationTokenSource();
        var lifetimeEntered=new TaskCompletionSource(TaskCreationOptions.RunContinuationsAsynchronously);
        var lifetimeCancelled=new TaskCompletionSource(TaskCreationOptions.RunContinuationsAsynchronously);
        await using var expired=await AgentRelay.OpenAsync(backend,selectedModel,"scoped-test",async(_,ct)=>{
            lifetimeEntered.TrySetResult();
            try{await Task.Delay(Timeout.Infinite,ct);}
            catch(OperationCanceledException){lifetimeCancelled.TrySetResult();throw;}
            return new ProviderReply("unreachable",null,null,0,0);
        },turnLifetime.Token);
        var pendingExpiry=Post(expired,Body(),expired.Ticket);
        await lifetimeEntered.Task.WaitAsync(TimeSpan.FromSeconds(5));
        turnLifetime.Cancel();
        await lifetimeCancelled.Task.WaitAsync(TimeSpan.FromSeconds(5));
        var expiry=await pendingExpiry.WaitAsync(TimeSpan.FromSeconds(5));
        await Wait(()=>expired.Stage=="本机代理请求已取消或超时",backend+" turn cancellation status");
        Check(expiry.Code==HttpStatusCode.BadGateway && !expired.Answered,
            backend+" cancelling the turn still cancels its shared inference");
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
