using System.Net;
using System.Net.Http.Headers;
using System.Net.Http.Json;
using System.Net.WebSockets;
using System.Text;
using System.Text.Json;
using System.Text.Json.Nodes;
using QPet.Integration;
using QPet.Social;

// Production ClientWebSocket + QqBridge + cooperative HTTP/outbox, with only the
// remote OneBot action responses supplied by a local deterministic fixture.
internal static class QqFileChecks
{
    private const string Token="qpet-onebot-component-fixture";
    private const string BridgeToken="qpet-files-bridge-fixture-0123456789abcdef";
    private static readonly byte[] FileBytes=Encoding.UTF8.GetBytes(new string('x',20000)+"\nfixture report");
    private static JsonObject File(string name="report.txt",string? source=null)=>new(){["type"]="file",["data"]=new JsonObject{
        ["file"]=source??"base64://"+Convert.ToBase64String(FileBytes),["name"]=name}};
    private static JsonObject Text(string text)=>new(){["type"]="text",["data"]=new JsonObject{["text"]=text}};
    private static async Task Acknowledge(WebSocket peer,JsonElement action,object data,bool ok=true)=>
        await peer.SendAsync(JsonSerializer.SerializeToUtf8Bytes(new{echo=action.GetProperty("echo").GetString(),status=ok?"ok":"failed",retcode=ok?0:1200,data}).AsMemory(),
            WebSocketMessageType.Text,true,CancellationToken.None);

    internal static async Task RunAsync(string root,Action<bool,string> check)
    {
        await using var gateway=await QqBridgeChecks.Gateway.OpenAsync();
        var settings=new SocialSettings{QqEnabled=true,OwnerQq="22201",Groups=["33301"],Gateway=gateway.Url+"/probe"};
        var messageAcknowledgements=0;
        await using var bridge=new QqBridge(()=>settings,(_,_)=>Task.FromResult(new SocialPlan(false,[],true,null,"inspect","cooperation:maibot")),
            (_,_)=>false,(_,_,_)=>messageAcknowledgements++,(_,_)=>{},()=>Token);
        var peer=await gateway.Connections.Reader.ReadAsync().AsTask().WaitAsync(TimeSpan.FromSeconds(8));
        await peer.SendAsync(JsonSerializer.SerializeToUtf8Bytes(new{post_type="meta_event",meta_event_type="lifecycle",sub_type="connect",self_id=90001}).AsMemory(),
            WebSocketMessageType.Text,true,CancellationToken.None);
        using(var ready=new CancellationTokenSource(TimeSpan.FromSeconds(5)))while(!bridge.Ready)await Task.Delay(10,ready.Token);
        async Task<JsonElement> Action()=>await gateway.Frames.Reader.ReadAsync().AsTask().WaitAsync(TimeSpan.FromSeconds(5));

        var upload=bridge.SendSegmentsAsync("qq-group:33301",new JsonArray(File("../../report?.txt")),"90001",CancellationToken.None,"33301");
        var action=await Action();var args=action.GetProperty("params");
        check(action.GetProperty("action").GetString()=="upload_group_file"&&args.GetProperty("group_id").GetString()=="33301"&&
            args.GetProperty("name").GetString()=="report.txt"&&Convert.FromBase64String(args.GetProperty("file").GetString()![9..]).SequenceEqual(FileBytes)&&
            !args.TryGetProperty("message",out _),"ordinary group files use the real LLBot upload action with sanitized names and bounded bytes, never a local path");
        await Acknowledge(peer,action,new{file_id="group-file-receipt"});
        var result=await upload;
        check(result.Sent&&result.MessageId is null&&result.Receipts is {Count:1}&&
            result.Receipts[0] is {Status:"sent",FileId:"group-file-receipt",Action:"upload_group_file",MessageId:null}&&messageAcknowledgements==0,
            "a group file_id is a typed successful upload receipt and is never inserted into QQ message-id bookkeeping");

        upload=bridge.SendSegmentsAsync("owner",new JsonArray(File()),"90001",CancellationToken.None,"22201");
        action=await Action();
        check(action.GetProperty("action").GetString()=="upload_private_file"&&action.GetProperty("params").GetProperty("user_id").GetString()=="22201",
            "ordinary private files use the configured owner and the verified private-file action schema");
        await Acknowledge(peer,action,new{file_id="private-file-receipt"});
        result=await upload;
        check(result.Sent&&result.MessageId is null&&result.Receipts is {Count:1}&&
            result.Receipts[0] is {Status:"sent",FileId:"private-file-receipt",Action:"upload_private_file",MessageId:null},
            "private file receipts confirm the actual upload action without inventing a message id");

        foreach(var source in new[]{"file:///C:/private.txt",@"C:\private.txt","/etc/passwd","http://127.0.0.1/private.txt","https://example.invalid/file"}){
            var denied=await bridge.SendSegmentsAsync("owner",new JsonArray(File(source:source)),"90001",CancellationToken.None,"22201");
            check(!denied.Sent&&!gateway.Frames.Reader.TryRead(out _),"the QQ sender accepts only already-normalized file bytes: "+source);
        }
        var wrongAccount=await bridge.SendSegmentsAsync("owner",new JsonArray(File()),"90002",CancellationToken.None,"22201");
        var wrongOwner=await bridge.SendSegmentsAsync("owner",new JsonArray(File()),"90001",CancellationToken.None,"22202");
        var wrongGroup=await bridge.SendSegmentsAsync("qq-group:44401",new JsonArray(File()),"90001",CancellationToken.None,"44401");
        check(!wrongAccount.Sent&&!wrongOwner.Sent&&!wrongGroup.Sent&&!gateway.Frames.Reader.TryRead(out _),
            "file uploads recheck account, recipient and group authorization before sending any OneBot action");
        upload=bridge.SendSegmentsAsync("owner",new JsonArray(File()),"90001",CancellationToken.None);
        action=await Action();await Acknowledge(peer,action,new{message_id=81234});
        result=await upload;
        check(!result.Sent&&result.Status=="unknown"&&result.Receipts?.Single() is {Status:"unknown",FileId:null,MessageId:null},
            "a file action with only message_id and no file_id remains uncertain");
        upload=bridge.SendSegmentsAsync("owner",new JsonArray(File()),"90001",CancellationToken.None);
        action=await Action();await Acknowledge(peer,action,new{file_id="not-a-success"},ok:false);
        result=await upload;
        check(!result.Sent&&result.Status=="failed"&&result.Receipts?.Single() is {Status:"failed",FileId:null,MessageId:null},
            "an explicitly failed file action cannot be made successful by a stray file_id");
        using(var canceled=new CancellationTokenSource()){
            upload=bridge.SendSegmentsAsync("owner",new JsonArray(File()),"90001",canceled.Token);
            action=await Action();canceled.Cancel();result=await upload;
            check(!result.Sent&&result.Status=="unknown"&&messageAcknowledgements==0,"canceling after a file action was sent preserves uncertainty instead of declaring failure or success");
        }

        var state=Path.Combine(root,"qq-file-outbox");
        var groupScope=new CooperationScope("group","33301","90001");
        var ownerScope=new CooperationScope("private","22201","90001");
        var scopes=new ScopeRegistry(state);scopes.Register(groupScope);scopes.Bind(groupScope,"file-group-stream");
        scopes.Register(ownerScope);scopes.Bind(ownerScope,"file-owner-stream");
        var options=new CooperationOptions{Enabled=true,DialogueAgent="maibot",ToolAgent="astrbot",QqEnabled=true,
            BotQq="90001",OwnerQq="22201",Groups=new(StringComparer.Ordinal){"33301"},BridgeToken=BridgeToken};
        async Task<OutboxResult> Send(CooperationScope scope,JsonArray segments,CancellationToken ct){
            var sent=await bridge.SendSegmentsAsync(scope.Kind=="private"?"owner":"qq-group:"+scope.Id,segments,scope.BotQq,ct,scope.Id);
            return new(sent.Status=="unknown"?"uncertain":sent.Status,long.TryParse(sent.MessageId,out var messageId)?messageId:null,
                Receipts:sent.Receipts);
        }
        using var orchestrator=new CompanionOrchestrator(state,()=>options,Send);
        await using var host=new CooperationHost(orchestrator);await host.StartAsync(0);
        using var http=new HttpClient(new SocketsHttpHandler{UseProxy=false,AllowAutoRedirect=false}){BaseAddress=new Uri($"http://127.0.0.1:{host.Port}/"),Timeout=TimeSpan.FromSeconds(80)};
        http.DefaultRequestHeaders.Authorization=new AuthenticationHeaderValue("Bearer",BridgeToken);
        static JsonObject Body(string id,JsonArray segments,string stream="file-group-stream")=>new(){["protocol"]=CompanionOrchestrator.Protocol,["deliveryId"]=id,["streamId"]=stream,["segments"]=segments};
        async Task<JsonObject> Response(Task<HttpResponseMessage> pending){using var response=await pending;check(response.IsSuccessStatusCode,"cooperative file callback returns a structured delivery result");return (await response.Content.ReadFromJsonAsync<JsonObject>())!;}

        var single=Body("one-file",new JsonArray(File()));
        var callback=http.PostAsJsonAsync("bridge/v1/deliveries",single);
        action=await Action();await Acknowledge(peer,action,new{file_id="durable-file"});
        var receipt=await Response(callback);
        check(receipt["status"]?.ToString()=="sent"&&receipt["qqMessageId"] is null&&receipt["fileReceipts"]?[0]?["fileId"]?.ToString()=="durable-file"&&
            receipt["completedActions"]?.GetValue<int>()==1,"file-only callbacks return an actual durable file receipt with null qqMessageId");
        var replay=await Response(http.PostAsJsonAsync("bridge/v1/deliveries",single));
        check(JsonNode.DeepEquals(receipt,replay)&&!gateway.Frames.Reader.TryRead(out _),"replaying a completed file delivery returns its stored receipt without uploading again");
        var restored=new QqOutbox(state).Get("mai-one-file");
        check(restored.Status=="sent"&&restored.FileReceipts.Single().FileId=="durable-file"&&restored.QqMessageId is null,
            "file-upload receipts survive a fresh outbox load separately from message receipts");

        var astrBody=new JsonObject{["protocol"]=CompanionOrchestrator.Protocol,["sessionId"]=ownerScope.AstrSessionId,
            ["deliveryId"]="astr-native-file",["segments"]=new JsonArray(File())};
        callback=http.PostAsJsonAsync("bridge/v1/astrbot/deliveries",astrBody);
        action=await Action();await Acknowledge(peer,action,new{file_id="astr-private-file"});
        receipt=await Response(callback);
        check(receipt["ok"]?.GetValue<bool>()==true&&receipt["status"]?.ToString()=="sent"&&receipt["receipt"] is null&&
            receipt["fileReceipts"]?[0]?["fileId"]?.ToString()=="astr-private-file"&&receipt["fileReceipts"]?[0]?["action"]?.ToString()=="upload_private_file",
            "AstrBot delayed file output receives the actual private-file receipt while its message receipt remains null");
        using(var status=await http.GetAsync("bridge/v1/astrbot/deliveries/astr-native-file?sessionId="+ownerScope.AstrSessionId)){
            var saved=await status.Content.ReadFromJsonAsync<JsonObject>();
            check(JsonNode.DeepEquals(receipt,saved)&&!gateway.Frames.Reader.TryRead(out _),
                "AstrBot file callback status reconciliation preserves the same typed receipt without another OneBot action");
        }

        var mixed=Body("mixed",new JsonArray(Text("before"),File(),Text("after")));
        callback=http.PostAsJsonAsync("bridge/v1/deliveries",mixed);
        action=await Action();check(action.GetProperty("action").GetString()=="send_group_msg","mixed delivery sends its leading message first");
        await Acknowledge(peer,action,new{message_id=91001});
        action=await Action();check(action.GetProperty("action").GetString()=="upload_group_file","mixed delivery sends files through a distinct second action");
        await Acknowledge(peer,action,new{file_id="middle-file"});
        action=await Action();
        var interrupted=new QqOutbox(state).Get("mai-mixed");
        check(interrupted.Status=="uncertain"&&interrupted.CompletedActions==2&&interrupted.TotalActions==3&&interrupted.FileReceipts.Single().FileId=="middle-file"&&interrupted.QqMessageId==91001,
            "each completed action is durable before the next action; a process restart retains partial receipts without replay");
        check(action.GetProperty("action").GetString()=="send_group_msg","mixed delivery preserves the trailing message order");
        await Acknowledge(peer,action,new{message_id=91002});receipt=await Response(callback);
        check(receipt["status"]?.ToString()=="sent"&&receipt["qqMessageId"]?.GetValue<long>()==91002&&receipt["completedActions"]?.GetValue<int>()==3&&
            receipt["receipts"]!.AsArray().Select(r=>r!["action"]!.ToString()).SequenceEqual(new[]{"send_group_msg","upload_group_file","send_group_msg"})&&
            receipt["receipts"]!.AsArray().All(r=>r?["status"]?.ToString()=="sent"),
            "mixed success exposes the ordered per-action receipts and only uses an actual message id for the legacy field");

        var partial=Body("partial-failure",new JsonArray(File(),Text("reject this")),"file-owner-stream");
        callback=http.PostAsJsonAsync("bridge/v1/deliveries",partial);
        action=await Action();await Acknowledge(peer,action,new{file_id="already-uploaded"});
        action=await Action();await Acknowledge(peer,action,new{},ok:false);receipt=await Response(callback);
        check(receipt["status"]?.ToString()=="uncertain"&&receipt["completedActions"]?.GetValue<int>()==1&&receipt["totalActions"]?.GetValue<int>()==2&&
            receipt["fileReceipts"]?[0]?["fileId"]?.ToString()=="already-uploaded"&&receipt["qqMessageId"] is null&&
            receipt["receipts"]?[1]?["status"]?.ToString()=="failed",
            "a rejected later action marks the batch uncertain and retains both the confirmed private file and the rejected action");
        await Response(http.PostAsJsonAsync("bridge/v1/deliveries",partial));
        check(!gateway.Frames.Reader.TryRead(out _),"replaying a partial failure never repeats the already uploaded file");

        var voice=new JsonObject{["type"]="record",["data"]=new JsonObject{
            ["file"]="base64://"+Convert.ToBase64String(Encoding.ASCII.GetBytes("RIFFfixture!WAVEfmt fixture audio bytes"))}};
        callback=http.PostAsJsonAsync("bridge/v1/deliveries",Body("revoked-batch-speech",new JsonArray(File(),Text("later text"),File(),voice)));
        action=await Action();options=options with{TtsEnabled=false};
        await Acknowledge(peer,action,new{file_id="before-speech-revocation"});receipt=await Response(callback);
        check(receipt["status"]?.ToString()=="uncertain"&&receipt["completedActions"]?.GetValue<int>()==1&&receipt["totalActions"]?.GetValue<int>()==4&&
            receipt["fileReceipts"]?[0]?["fileId"]?.ToString()=="before-speech-revocation"&&receipt["receipts"]?[1]?["status"]?.ToString()=="failed"&&
            !gateway.Frames.Reader.TryRead(out _),"revoking speech while a file awaits ACK stops every remaining action of the original voice batch and preserves its uploaded prefix");
        options=options with{TtsEnabled=true};
        var oversized=Body("over-total-before-first-send",new JsonArray(Text("must stay unsent"),
            File(source:"base64://"+Convert.ToBase64String(new byte[3*1024*1024])),
            File(source:"base64://"+Convert.ToBase64String(new byte[2*1024*1024+1]))));
        var oversizedResult=await orchestrator.AcceptReplyAsync(oversized,CancellationToken.None);
        check(oversizedResult.Status=="failed"&&oversizedResult.Receipts is null&&!gateway.Frames.Reader.TryRead(out _),
            "splitting cannot bypass the full batch's five-MiB preflight or send a text prefix before a later attachment is rejected");

        var blocker=Body("queue-blocker",new JsonArray(File()));
        var blocked=orchestrator.AcceptReplyAsync(blocker,CancellationToken.None);
        action=await Action();
        using(var queued=new CancellationTokenSource(TimeSpan.FromMilliseconds(50))){
            var notSent=await orchestrator.AcceptReplyAsync(Body("queue-canceled",new JsonArray(File())),queued.Token);
            check(notSent.Status=="failed"&&new QqOutbox(state).Get("mai-queue-canceled").Status=="unknown"&&
                !gateway.Frames.Reader.TryRead(out _),"canceling a file delivery while it waits in the queue performs no action and does not invent an uncertain upload");
        }
        using(var queued=new CancellationTokenSource(TimeSpan.FromMilliseconds(50))){
            var pending=await orchestrator.AcceptReplyAsync(blocker,queued.Token);
            check(pending.Status=="sending"&&pending.TotalActions==1&&!gateway.Frames.Reader.TryRead(out _),
                "a canceled duplicate waiting behind the same file upload returns its true pending state without canceling that upload");
        }
        using(var queued=new CancellationTokenSource(TimeSpan.FromMilliseconds(50))){
            var rejected=false;
            try{await orchestrator.AcceptReplyAsync(Body("queue-blocker",new JsonArray(File("changed.txt"))),queued.Token);}
            catch(InvalidDataException){rejected=true;}
            check(rejected&&!gateway.Frames.Reader.TryRead(out _),"queue cancellation cannot bypass the original delivery fingerprint check");
        }
        await Acknowledge(peer,action,new{file_id="queue-blocker-done"});
        check((await blocked).Status=="sent","an unrelated queued cancellation leaves the original file delivery able to finish normally");

        var uncertain=Body("lost-ack",new JsonArray(File(),Text("connection will close")));
        callback=http.PostAsJsonAsync("bridge/v1/deliveries",uncertain);
        action=await Action();await Acknowledge(peer,action,new{file_id="before-disconnect"});
        action=await Action();settings=settings with{QqEnabled=false};
        await peer.CloseOutputAsync(WebSocketCloseStatus.NormalClosure,"fixture disconnect",CancellationToken.None);
        receipt=await Response(callback);
        check(receipt["status"]?.ToString()=="uncertain"&&receipt["completedActions"]?.GetValue<int>()==1&&receipt["fileReceipts"]?[0]?["fileId"]?.ToString()=="before-disconnect",
            "losing a later message acknowledgement preserves the successful upload and marks the whole batch uncertain");
        replay=await Response(http.PostAsJsonAsync("bridge/v1/deliveries",uncertain));
        check(JsonNode.DeepEquals(receipt,replay)&&!gateway.Frames.Reader.TryRead(out _),"uncertain mixed deliveries reconcile the same id without resending any action");
        check(gateway.BadCredentials==0,"all file actions use the authenticated loopback OneBot fixture");
    }
}
