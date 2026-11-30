using System.Net;
using System.Collections.Concurrent;
using System.Net.Sockets;
using System.Net.WebSockets;
using System.Text.Json;
using System.Text.Json.Nodes;
using System.Threading.Channels;
using Microsoft.AspNetCore.Builder;
using Microsoft.AspNetCore.Hosting;
using Microsoft.AspNetCore.Hosting.Server;
using Microsoft.AspNetCore.Hosting.Server.Features;
using Microsoft.AspNetCore.Http;
using Microsoft.Extensions.DependencyInjection;
using Microsoft.Extensions.Logging;
using QPet.Social;

// The real bridge and ClientWebSocket talk only to this in-memory loopback fixture.
// No panel process, named pipe, profile, Credential Manager or QQ service is used.
internal static class QqBridgeChecks
{
    private const string Token="qpet-onebot-component-fixture";
    private const string PrivateBody="fixture-private-gateway-detail";

    internal static async Task RunAsync(Action<bool,string> check)
    {
        await using var gateway=await Gateway.OpenAsync();
        var config=new SocialSettings{OwnerQq="22201",Gateway=gateway.Url+"/probe"};
        int decisions=0,acknowledgements=0,finished=0;
        var observed=new List<string>();
        await using var bridge=new QqBridge(()=>Volatile.Read(ref config),(_,_)=>{
            Interlocked.Increment(ref decisions);
            return Task.FromResult(new SocialPlan(false,[],true,null,"inspect","offline"));
        },(_,_)=>false,(_,_,_)=>Interlocked.Increment(ref acknowledgements),
            (_,_)=>Interlocked.Increment(ref finished),()=>Token);

        void Configure(string address,bool enabled=true)
        {
            Volatile.Write(ref config,config with{QqEnabled=enabled,Gateway=address});
            bridge.Reconnect();
        }
        async Task Until(Func<bool> condition,string label)
        {
            using var timeout=new CancellationTokenSource(TimeSpan.FromSeconds(8));
            try{
                while(true){
                    observed.Add(bridge.Status);
                    if(condition())return;
                    await Task.Delay(25,timeout.Token);
                }
            }catch(OperationCanceledException){throw new Exception("Timed out: "+label);}
        }

        foreach(var code in new[]{401,403,404,200}){
            Configure(gateway.Url+"/status/"+code);
            await Until(()=>bridge.Status.Contains("HTTP "+code,StringComparison.Ordinal),"QQ HTTP "+code);
            check(!bridge.Ready,"QQ reports HTTP "+code+" handshake failure without marking the gateway ready");
        }

        using(var refused=new Socket(AddressFamily.InterNetwork,SocketType.Stream,ProtocolType.Tcp)){
            refused.Bind(new IPEndPoint(IPAddress.Loopback,0));
            Configure("ws://127.0.0.1:"+((IPEndPoint)refused.LocalEndPoint!).Port+"/");
            await Until(()=>bridge.Status.Contains("端口拒绝连接",StringComparison.Ordinal),"QQ connection refused");
            check(!bridge.Ready,"QQ distinguishes a non-listening local port from an authentication failure");
        }

        Configure(gateway.Url+"/probe");
        var peer=await gateway.Connections.Reader.ReadAsync().AsTask().WaitAsync(TimeSpan.FromSeconds(8));
        await Until(()=>bridge.Status.Contains("等待 OneBot v11 事件确认",StringComparison.Ordinal),"QQ unverified websocket");
        check(!bridge.Ready,"a real WebSocket upgrade alone does not establish OneBot readiness");

        await SendAsync(peer,new{hello="another websocket protocol"});
        await Until(()=>bridge.Status.Contains("不符合 OneBot v11",StringComparison.Ordinal),"QQ foreign protocol");
        check(!bridge.Ready,"a different JSON websocket protocol remains unverified");

        await SendAsync(peer,new{post_type="meta_event",meta_event_type="lifecycle",sub_type="connect",self_id=90001,time=1});
        await Until(()=>bridge.Ready&&bridge.Status=="OneBot v11 已连接","QQ lifecycle");
        check(bridge.Ready,"a valid OneBot lifecycle event confirms the real ClientWebSocket connection");

        await SendAsync(peer,Heartbeat(false));
        await Until(()=>!bridge.Ready&&bridge.Status.Contains("QQ 账号离线",StringComparison.Ordinal),"QQ offline heartbeat");
        check(!bridge.Ready,"an offline QQ heartbeat removes readiness while the gateway transport stays open");

        await SendAsync(peer,Heartbeat(true));
        await Until(()=>bridge.Ready&&bridge.Status=="OneBot v11 已连接","QQ healthy heartbeat");
        check(bridge.Ready,"a healthy QQ heartbeat restores readiness on the same connection");

        await peer.CloseOutputAsync(WebSocketCloseStatus.NormalClosure,PrivateBody,CancellationToken.None);
        await Until(()=>!bridge.Ready&&bridge.Status.Contains("代码 1000",StringComparison.Ordinal),"QQ peer closure");
        check(!bridge.Ready,"normal gateway closure reports its code and immediately clears readiness");

        Configure(gateway.Url+"/probe",enabled:false);
        await Until(()=>bridge.Status=="已关闭"&&!bridge.Ready,"QQ disable");
        var stoppedAt=gateway.Requests;
        await Task.Delay(1800); // Cross one complete retry interval after observing the disabled state.
        check(!bridge.Ready&&bridge.Status=="已关闭"&&gateway.Requests==stoppedAt,
            "disabling QQ stops its automatic reconnect loop");

        check(gateway.BadCredentials==0&&gateway.TextFrames==0&&decisions==0&&acknowledgements==0&&finished==0&&
            observed.All(s=>!s.Contains(Token,StringComparison.Ordinal)&&!s.Contains(PrivateBody,StringComparison.Ordinal)),
            "QQ diagnostics use only the injected fixture token, send no actions and expose no private details");
        await DeliveryChecksAsync(check);
        await FileDeliveryChecksAsync(check);
        await NativeSocketChecksAsync(check);
    }

    private static async Task NativeSocketChecksAsync(Action<bool,string> check)
    {
        await using var gateway=await Gateway.OpenAsync();
        var settings=new SocialSettings{QqEnabled=true,OwnerQq="22201",Groups=["33301"],Gateway=gateway.Url+"/probe"};
        var observed=Channel.CreateUnbounded<(string Account,CancellationToken Connection,Func<bool> Ready)>();
        await using var bridge=new QqBridge(()=>settings,(_,_)=>Task.FromResult(new SocialPlan(false,[],true,null,"","")),
            (_,_)=>false,(_,_,_)=>{},(_,_)=>{},()=>Token,nativeEvent:(raw,_,ct,ready)=>{
                if(raw.GetProperty("post_type").GetString()=="message")
                    observed.Writer.TryWrite((raw.GetProperty("self_id").ToString(),ct,ready));
            });
        var peer=await gateway.Connections.Reader.ReadAsync().AsTask().WaitAsync(TimeSpan.FromSeconds(5));
        object Message(int id,int account)=>new{post_type="message",message_type="group",sub_type="normal",self_id=account,
            user_id=22201,group_id=33301,message_id=id,message="fixture",time=DateTimeOffset.UtcNow.ToUnixTimeSeconds()};
        await SendAsync(peer,Message(1,90001));
        using var timeout=new CancellationTokenSource(TimeSpan.FromSeconds(5));
        while(!bridge.Ready)await Task.Delay(10,timeout.Token);
        check(!observed.Reader.TryRead(out _),"native QQ plugin ingress cannot authenticate itself with a message frame");
        await SendAsync(peer,new{post_type="meta_event",meta_event_type="lifecycle",sub_type="connect",self_id=90001,time=1});
        await SendAsync(peer,Message(2,90002));
        await SendAsync(peer,Message(3,90001));
        var accepted=await observed.Reader.ReadAsync(timeout.Token);
        check(accepted.Account=="90001"&&accepted.Ready()&&!observed.Reader.TryRead(out _),
            "native QQ event ingress binds the bearer-authenticated socket's controller account and rejects another self ID");
        await SendAsync(peer,Heartbeat(false));
        while(bridge.Ready)await Task.Delay(10,timeout.Token);
        await SendAsync(peer,Heartbeat(true));
        // Wait until the fresh epoch processes an event, so the old lease
        // cannot pass due to a race with the fixture heartbeat.
        await SendAsync(peer,Message(4,90001));
        var after=await observed.Reader.ReadAsync(timeout.Token);
        check(!accepted.Ready()&&after.Ready(),"once offline, old event leases remain revoked even after a healthy heartbeat");
        bridge.Reconnect();
        while(!after.Connection.IsCancellationRequested)await Task.Delay(10,timeout.Token);
        check(!after.Ready(),"reconnect invalidates exact socket generation for native QQ replies");
    }

    private static async Task FileDeliveryChecksAsync(Action<bool,string> check)
    {
        await using var gateway=await Gateway.OpenAsync();
        var config=new SocialSettings{QqEnabled=true,OwnerQq="22201",Groups=["33301"],Gateway=gateway.Url+"/probe"};
        int acknowledged=0;
        var messageReceipts=new ConcurrentQueue<QqSendReceipt>();
        await using var bridge=new QqBridge(()=>Volatile.Read(ref config),(_,_)=>
            Task.FromResult(new SocialPlan(false,[],true,null,"inspect","cooperation:maibot")),
            (_,_)=>false,(_,_,_)=>Interlocked.Increment(ref acknowledged),(_,_)=>{},()=>Token,messageReceipts.Enqueue);
        var peer=await gateway.Connections.Reader.ReadAsync().AsTask().WaitAsync(TimeSpan.FromSeconds(8));
        await SendAsync(peer,new{post_type="meta_event",meta_event_type="lifecycle",sub_type="connect",self_id=90001,time=1});
        using(var timeout=new CancellationTokenSource(TimeSpan.FromSeconds(5)))
            while(!bridge.Ready)await Task.Delay(10,timeout.Token);

        const string SmallFile="base64://ZmlsZQ==";
        static JsonObject Text(string text)=>new(){["type"]="text",["data"]=new JsonObject{["text"]=text}};
        static JsonObject File(string name,string payload=SmallFile)=>new(){["type"]="file",["data"]=new JsonObject{["name"]=name,["file"]=payload}};
        static JsonObject Media(string type)=>new(){["type"]=type,["data"]=new JsonObject{["file"]=SmallFile}};
        Task<JsonElement> Next()=>gateway.Frames.Reader.ReadAsync().AsTask().WaitAsync(TimeSpan.FromSeconds(5));
        ValueTask Reply(JsonElement action,object? data,string status="ok",int retcode=0)=>
            SendAsync(peer,new{echo=action.GetProperty("echo").GetString(),status,retcode,data});
        static IReadOnlyList<QqActionReceipt> Receipts(QqSendResult result)=>result.Receipts??[];

        // Larger than a single fixture receive buffer, so a truncated WebSocket
        // message cannot accidentally make small-file-only tests pass.
        var largePayload="base64://"+Convert.ToBase64String(Enumerable.Range(0,12000).Select(i=>(byte)(i%251)).ToArray());
        var privateFile=bridge.SendSegmentsAsync("owner",new JsonArray(File("分析报告.pdf",largePayload)),"90001",CancellationToken.None,"22201");
        var action=await Next();
        var args=action.GetProperty("params");
        check(action.GetProperty("action").GetString()=="upload_private_file"&&args.GetProperty("user_id").GetString()=="22201"&&
            args.GetProperty("name").GetString()=="分析报告.pdf"&&args.GetProperty("file").GetString()==largePayload&&
            !args.TryGetProperty("message",out _)&&!args.TryGetProperty("group_id",out _),
            "private ordinary files use upload_private_file with the original name and complete inline bytes");
        await Reply(action,new{file_id="private-file-uuid"});
        var result=await privateFile.WaitAsync(TimeSpan.FromSeconds(5));
        check(result.Sent&&result.Status=="sent"&&result.MessageId is null&&Receipts(result) is [{Action:"upload_private_file",Status:"sent",FileId:"private-file-uuid",MessageId:null,Name:"分析报告.pdf"}]&&
            acknowledged==0&&messageReceipts.IsEmpty,
            "a file_id-only acknowledgement confirms a private file without inventing a message id or quote receipt");

        var groupFile=bridge.SendSegmentsAsync("qq-group:33301",new JsonArray(File("group.txt")),"90001",CancellationToken.None,"33301");
        action=await Next();args=action.GetProperty("params");
        check(action.GetProperty("action").GetString()=="upload_group_file"&&args.GetProperty("group_id").GetString()=="33301"&&
            args.GetProperty("name").GetString()=="group.txt"&&!args.TryGetProperty("user_id",out _)&&!args.TryGetProperty("message",out _),
            "group ordinary files use upload_group_file for the already authorized target");
        await Reply(action,new{file_id="/group-file-uuid",message_id=999999});
        result=await groupFile.WaitAsync(TimeSpan.FromSeconds(5));
        check(result.Sent&&result.MessageId is null&&Receipts(result) is [{Action:"upload_group_file",Status:"sent",FileId:"/group-file-uuid",MessageId:null}]&&
            acknowledged==0&&messageReceipts.IsEmpty,
            "file actions retain file identity separately even if a gateway adds an unrelated message_id");

        var mediaSegments=new JsonArray(Text("media regression"),Media("image"),Media("record"),Media("video"));
        var media=bridge.SendSegmentsAsync("qq-group:33301",mediaSegments,"90001",CancellationToken.None);
        action=await Next();
        check(action.GetProperty("action").GetString()=="send_group_msg"&&
            JsonNode.DeepEquals(JsonNode.Parse(action.GetProperty("params").GetProperty("message").GetRawText()),mediaSegments),
            "text, image, record and video retain the existing ordinary message action and segment order");
        await Reply(action,new{message_id=910001});
        result=await media.WaitAsync(TimeSpan.FromSeconds(5));
        check(result.Sent&&result.MessageId=="910001"&&Receipts(result) is [{Action:"send_group_msg",Status:"sent",MessageId:"910001",FileId:null}]&&acknowledged==1,
            "ordinary multimedia delivery still uses a real QQ message acknowledgement");

        var mixed=bridge.SendSegmentsAsync("qq-group:33301",new JsonArray(Text("before"),Media("image"),File("first.txt"),File("second.txt"),Text("after")),"90001",CancellationToken.None);
        var expectedActions=new[]{"send_group_msg","upload_group_file","upload_group_file","send_group_msg"};
        var actualActions=new List<string>();
        for(int index=0;index<expectedActions.Length;index++){
            action=await Next();actualActions.Add(action.GetProperty("action").GetString()!);args=action.GetProperty("params");
            check(actualActions[index]==expectedActions[index]&&!gateway.Frames.Reader.TryRead(out _),
                "mixed file delivery waits for each preceding acknowledgement at step "+index);
            if(index==0)check(args.GetProperty("message").GetArrayLength()==2&&args.GetProperty("message")[0].GetProperty("data").GetProperty("text").GetString()=="before",
                "a contiguous text and image prefix remains one message before the first file");
            else if(index is 1 or 2)check(args.GetProperty("name").GetString()==(index==1?"first.txt":"second.txt"),
                "each file keeps its own name and position in a mixed delivery");
            else check(args.GetProperty("message").GetArrayLength()==1&&args.GetProperty("message")[0].GetProperty("data").GetProperty("text").GetString()=="after",
                "the trailing message is delivered only after both files");
            await Reply(action,index is 1 or 2?(object)new{file_id="mixed-file-"+index}:new{message_id=910010+index});
        }
        result=await mixed.WaitAsync(TimeSpan.FromSeconds(5));
        var mixedReceipts=Receipts(result);
        check(result.Sent&&result.Status=="sent"&&mixedReceipts.Count==4&&mixedReceipts.Select(x=>x.Action).SequenceEqual(expectedActions)&&
            mixedReceipts.All(x=>x.Status=="sent")&&mixedReceipts[0].MessageId=="910010"&&mixedReceipts[1].FileId=="mixed-file-1"&&
            mixedReceipts[2].FileId=="mixed-file-2"&&mixedReceipts[3].MessageId=="910013"&&
            mixedReceipts.Where(x=>x.FileId is not null).All(x=>x.MessageId is null)&&!gateway.Frames.Reader.TryRead(out _),
            "a mixed delivery retains ordered receipts for every message and file without an extra send after upload");

        var invalidReplies=new (string Name,string Status,int Retcode,object? Data)[]{
            ("empty data","ok",0,new{}),
            ("message id only","ok",0,new{message_id=920001}),
            ("empty file id","ok",0,new{file_id=""}),
            ("missing data","ok",0,null),
            ("failed status","failed",1200,new{file_id="not-confirmed"}),
            ("async status","async",0,new{file_id="not-confirmed"}),
            ("nonzero retcode","ok",1,new{file_id="not-confirmed"})
        };
        foreach(var invalid in invalidReplies){
            var before=gateway.TextFrames;
            var pending=bridge.SendSegmentsAsync("owner",new JsonArray(File("unconfirmed.txt"),Text("must not follow")),"90001",CancellationToken.None);
            action=await Next();await Reply(action,invalid.Data,invalid.Status,invalid.Retcode);
            result=await pending.WaitAsync(TimeSpan.FromSeconds(5));
            check(!result.Sent&&result.MessageId is null&&Receipts(result).All(x=>x.Status!="sent")&&
                gateway.TextFrames==before+1&&!gateway.Frames.Reader.TryRead(out _),
                "file acknowledgement with "+invalid.Name+" is not successful and stops subsequent actions");
        }

        var partial=bridge.SendSegmentsAsync("qq-group:33301",new JsonArray(Text("confirmed prefix"),File("failed.txt"),Text("must not follow")),"90001",CancellationToken.None);
        action=await Next();await Reply(action,new{message_id=930001});
        action=await Next();await Reply(action,null,"failed",1200);
        result=await partial.WaitAsync(TimeSpan.FromSeconds(5));
        check(!result.Sent&&result.Status=="unknown"&&Receipts(result) is [
                {Action:"send_group_msg",Status:"sent",MessageId:"930001"},
                {Action:"upload_group_file",Status:"failed"}]&&!gateway.Frames.Reader.TryRead(out _),
            "failure after a confirmed prefix preserves both receipts and marks the whole batch uncertain");

        var revoked=bridge.SendSegmentsAsync("qq-group:33301",new JsonArray(File("already-started.txt"),Text("revoked suffix")),"90001",CancellationToken.None);
        action=await Next();
        Volatile.Write(ref config,config with{Groups=[]});
        await Reply(action,new{file_id="confirmed-before-revocation"});
        result=await revoked.WaitAsync(TimeSpan.FromSeconds(5));
        check(!result.Sent&&result.Status=="unknown"&&Receipts(result).Any(x=>x is {Action:"upload_group_file",Status:"sent",FileId:"confirmed-before-revocation"})&&
            !gateway.Frames.Reader.TryRead(out _),
            "authorization is checked again before the next action while already confirmed files retain their receipt");
        Volatile.Write(ref config,config with{Groups=["33301"]});

        using(var cancelled=new CancellationTokenSource()){
            var interrupted=bridge.SendSegmentsAsync("owner",new JsonArray(Text("confirmed before cancellation"),File("cancelled.txt"),Text("cancelled suffix")),"90001",cancelled.Token);
            action=await Next();await Reply(action,new{message_id=940001});
            var lateAction=await Next();
            cancelled.Cancel();
            result=await interrupted.WaitAsync(TimeSpan.FromSeconds(5));
            check(!result.Sent&&result.Status=="unknown"&&Receipts(result) is [
                    {Action:"send_private_msg",Status:"sent",MessageId:"940001"},
                    {Action:"upload_private_file",Status:"unknown"}]&&!gateway.Frames.Reader.TryRead(out _),
                "cancellation after dispatch leaves an uncertain file receipt and does not send the remaining batch");
            var priorAcknowledged=acknowledged;
            await Reply(lateAction,new{file_id="late-file-id",message_id=940099});
            var nextMessage=bridge.SendSegmentsAsync("owner",new JsonArray(Text("after late acknowledgement")),"90001",CancellationToken.None);
            action=await Next();
            check(action.GetProperty("action").GetString()=="send_private_msg"&&
                action.GetProperty("params").GetProperty("message")[0].GetProperty("data").GetProperty("text").GetString()=="after late acknowledgement",
                "a late file acknowledgement never triggers an automatic file retry");
            await Reply(action,new{message_id=940002});
            check((await nextMessage.WaitAsync(TimeSpan.FromSeconds(5))).Sent&&acknowledged==priorAcknowledged+1&&
                !messageReceipts.Any(x=>x.MessageId=="940099")&&!gateway.Frames.Reader.TryRead(out _),
                "late file acknowledgements cannot become ordinary message receipts or resurrect cancelled suffixes");
        }

        var beforeInvalid=gateway.TextFrames;
        foreach(var payload in new[]{"file:///private/report.pdf","/tmp/private-report.pdf","base64://invalid!"}){
            result=await bridge.SendSegmentsAsync("owner",new JsonArray(Text("must not precede invalid attachment"),File("invalid.pdf",payload)),"90001",CancellationToken.None);
            check(!result.Sent,"invalid ordinary file input is rejected before dispatch: "+payload.Split(':')[0]);
        }
        var oversized="base64://"+Convert.ToBase64String(new byte[4*1024*1024+1]);
        result=await bridge.SendSegmentsAsync("owner",new JsonArray(Text("must not precede oversized file"),File("too-large.bin",oversized)),"90001",CancellationToken.None);
        check(!result.Sent,"an ordinary file exceeding the per-file limit is rejected before any message prefix");
        var nearLimit="base64://"+Convert.ToBase64String(new byte[3*1024*1024]);
        var overTotal="base64://"+Convert.ToBase64String(new byte[2*1024*1024+1]);
        result=await bridge.SendSegmentsAsync("owner",new JsonArray(File("one.bin",nearLimit),File("two.bin",overTotal)),"90001",CancellationToken.None);
        check(!result.Sent,"ordinary files exceeding the combined attachment limit are rejected as one batch");
        using(var cancelled=new CancellationTokenSource()){
            cancelled.Cancel();
            result=await bridge.SendSegmentsAsync("owner",new JsonArray(File("not-started.txt")),"90001",cancelled.Token);
            check(!result.Sent&&result.Status=="failed","cancellation before dispatch is a definite non-send");
        }
        check(gateway.TextFrames==beforeInvalid&&!gateway.Frames.Reader.TryRead(out _),
            "preflight rejects local paths, invalid bytes, excessive files and cancelled work before external side effects");
    }

    private static async Task DeliveryChecksAsync(Action<bool,string> check)
    {
        await using var gateway=await Gateway.OpenAsync();
        var config=new SocialSettings{QqEnabled=true,OwnerQq="22201",Groups=["33301"],Gateway=gateway.Url+"/probe"};
        var received=new TaskCompletionSource<Incoming>(TaskCreationOptions.RunContinuationsAsynchronously);
        var receipts=new ConcurrentQueue<QqSendReceipt>();
        var quoteIdentity=new TaskCompletionSource<(string Account,string Target,string Scope,string Message)>(TaskCreationOptions.RunContinuationsAsynchronously);
        int acknowledged=0;
        await using var bridge=new QqBridge(()=>config,(input,_)=>{
            received.TrySetResult(input);return Task.FromResult(new SocialPlan(false,[],true,null,"inspect","cooperation:maibot"));
        },(_,_)=>false,(_,_,_)=>acknowledged++,(_,_)=>{},()=>Token,receipts.Enqueue,
            (account,target,scope,message)=>{quoteIdentity.TrySetResult((account,target,scope,message));return false;});
        var peer=await gateway.Connections.Reader.ReadAsync().AsTask().WaitAsync(TimeSpan.FromSeconds(8));
        await SendAsync(peer,new{post_type="meta_event",meta_event_type="lifecycle",sub_type="connect",self_id=90001,time=1});
        using(var timeout=new CancellationTokenSource(TimeSpan.FromSeconds(5)))
            while(!bridge.Ready)await Task.Delay(10,timeout.Token);
        check(bridge.ConnectedAccount=="90001","the cooperative sender binds the actual OneBot account");

        await SendAsync(peer,new{post_type="message",message_type="group",self_id=90001,user_id=22201,group_id=33301,message_id=7001,time=1,
            message=new object[]{new{type="at",data=new{qq="90001"}},new{type="text",data=new{text="fixture question"}},new{type="image",data=new{url="https://example.invalid/fixture.png"}}}});
        var incoming=await received.Task.WaitAsync(TimeSpan.FromSeconds(5));
        check(incoming.AccountId=="90001"&&incoming.Segments?.GetArrayLength()==3&&incoming.Addressed,
            "cooperative ingress retains real account, mentions and media segments beyond the receive document lifetime");

        var segments=JsonNode.Parse("[{\"type\":\"text\",\"data\":{\"text\":\"fixture answer\"}}]")!.AsArray();
        var task=bridge.SendSegmentsAsync("owner",segments,"90001",CancellationToken.None);
        var action=await gateway.Frames.Reader.ReadAsync().AsTask().WaitAsync(TimeSpan.FromSeconds(5));
        check(action.GetProperty("action").GetString()=="send_private_msg"&&action.GetProperty("params").GetProperty("user_id").GetString()=="22201",
            "cooperative replies use the authenticated OneBot connection and configured private recipient");
        await SendAsync(peer,new{echo=action.GetProperty("echo").GetString(),status="ok",retcode=0,data=new{message_id=900002}});
        var sent=await task;
        check(sent.Sent&&sent.MessageId=="900002"&&sent.Status=="sent"&&acknowledged==1,
            "sent is reported only with the actual OneBot message receipt");

        var wrongAccount=await bridge.SendSegmentsAsync("owner",segments,"90002",CancellationToken.None);
        var forbiddenGroup=await bridge.SendSegmentsAsync("qq-group:44401",segments,"90001",CancellationToken.None);
        var localFile=await bridge.SendSegmentsAsync("owner",JsonNode.Parse("[{\"type\":\"image\",\"data\":{\"file\":\"file:///private.png\"}}]")!.AsArray(),"90001",CancellationToken.None);
        check(!wrongAccount.Sent&&!forbiddenGroup.Sent&&!localFile.Sent&&!gateway.Frames.Reader.TryRead(out _),
            "account mismatch, unapproved groups and local-file uploads never reach the gateway");

        var missingReceipt=bridge.SendSegmentsAsync("owner",segments,"90001",CancellationToken.None);
        action=await gateway.Frames.Reader.ReadAsync().AsTask().WaitAsync(TimeSpan.FromSeconds(5));
        await SendAsync(peer,new{echo=action.GetProperty("echo").GetString(),status="ok",retcode=0,data=new{}});
        var unknown=await missingReceipt;
        check(!unknown.Sent&&unknown.Status=="unknown"&&acknowledged==1,
            "an action response without a QQ message id remains uncertain and is never called sent");

        var native=bridge.SendLineAsync("owner",new SocialLine("native fixture",null),CancellationToken.None,"90001","22201");
        action=await gateway.Frames.Reader.ReadAsync().AsTask().WaitAsync(TimeSpan.FromSeconds(5));
        config=config with{OwnerQq="22202"};
        await SendAsync(peer,new{post_type="meta_event",meta_event_type="lifecycle",sub_type="connect",self_id=90002,time=2});
        await SendAsync(peer,new{echo=action.GetProperty("echo").GetString(),status="ok",retcode=0,data=new{message_id=900003}});
        check(await native&&receipts.Last() is {AccountId:"90001",TargetId:"22201",Direct:true,MessageId:"900003"},
            "QQ receipts retain the actual sending account and recipient when configuration changes before acknowledgement");
        var wrongNative=await bridge.SendLineAsync("owner",new SocialLine("must not send",null),CancellationToken.None,"90001","22201");
        var wrongRecipient=await bridge.SendSegmentsAsync("owner",segments,"90002",CancellationToken.None,"22201");
        check(!wrongNative&&!wrongRecipient.Sent&&!gateway.Frames.Reader.TryRead(out _),
            "native and cooperative private replies cannot move to a newly selected account or owner");
        await SendAsync(peer,new{post_type="message",message_type="group",self_id=90002,user_id=22201,group_id=33301,message_id=7002,time=2,
            message=new object[]{new{type="reply",data=new{id="900003"}},new{type="text",data=new{text="quoted fixture"}}}});
        var quote=await quoteIdentity.Task.WaitAsync(TimeSpan.FromSeconds(5));
        check(quote==("90002","33301","qq-group:33301","900003"),
            "QQ quote recognition receives the actual account and conversation instead of legacy scope alone");
    }

    private static object Heartbeat(bool online)=>new{
        post_type="meta_event",meta_event_type="heartbeat",self_id=90001,time=1,
        status=new{online,good=online},interval=30000};

    private static ValueTask SendAsync(WebSocket socket,object value)=>
        socket.SendAsync(JsonSerializer.SerializeToUtf8Bytes(value).AsMemory(),WebSocketMessageType.Text,true,CancellationToken.None);

    internal sealed class Gateway : IAsyncDisposable
    {
        private readonly WebApplication app;
        private int requests,badCredentials,textFrames;
        internal int Requests=>Volatile.Read(ref requests);
        internal int BadCredentials=>Volatile.Read(ref badCredentials);
        internal int TextFrames=>Volatile.Read(ref textFrames);
        internal string Url{get;private set;}="";
        internal Channel<WebSocket> Connections{get;}=Channel.CreateUnbounded<WebSocket>();
        internal Channel<JsonElement> Frames{get;}=Channel.CreateUnbounded<JsonElement>();

        private Gateway()
        {
            var builder=WebApplication.CreateSlimBuilder(new WebApplicationOptions{Args=[]});
            builder.Logging.ClearProviders();
            builder.WebHost.ConfigureKestrel(options=>options.Listen(IPAddress.Loopback,0));
            app=builder.Build();
            app.UseWebSockets();
            app.Run(HandleAsync);
        }

        internal static async Task<Gateway> OpenAsync()
        {
            var gateway=new Gateway();
            try{
                await gateway.app.StartAsync();
                var address=gateway.app.Services.GetRequiredService<IServer>().Features.Get<IServerAddressesFeature>()!.Addresses.Single();
                gateway.Url="ws"+address[4..].TrimEnd('/');
                return gateway;
            }catch{await gateway.DisposeAsync();throw;}
        }

        private async Task HandleAsync(HttpContext context)
        {
            Interlocked.Increment(ref requests);
            if(context.Request.Headers.Authorization!="Bearer "+Token){
                Interlocked.Increment(ref badCredentials);context.Response.StatusCode=401;return;
            }
            if(context.Request.Path.StartsWithSegments("/status",out var remainder)&&int.TryParse(remainder.Value?.Trim('/'),out var code)){
                context.Response.StatusCode=code;await context.Response.WriteAsync(PrivateBody);return;
            }
            if(!context.WebSockets.IsWebSocketRequest){context.Response.StatusCode=400;return;}
            using var socket=await context.WebSockets.AcceptWebSocketAsync();
            Connections.Writer.TryWrite(socket);
            try{
                var buffer=new byte[4096];
                while(socket.State is WebSocketState.Open or WebSocketState.CloseSent){
                    using var message=new MemoryStream();
                    ValueWebSocketReceiveResult frame;
                    do{
                        frame=await socket.ReceiveAsync(buffer.AsMemory(),context.RequestAborted);
                        if(frame.MessageType==WebSocketMessageType.Close)return;
                        message.Write(buffer,0,frame.Count);
                        if(message.Length>8*1024*1024)throw new IOException("Fixture action exceeds its bounded upload size.");
                    }while(!frame.EndOfMessage);
                    if(frame.MessageType==WebSocketMessageType.Text){
                        Interlocked.Increment(ref textFrames);
                        using var value=JsonDocument.Parse(message.ToArray());
                        Frames.Writer.TryWrite(value.RootElement.Clone());
                    }
                }
            }catch(Exception error)when(error is WebSocketException or IOException or OperationCanceledException){}
        }

        public async ValueTask DisposeAsync()
        {
            Connections.Writer.TryComplete();
            Frames.Writer.TryComplete();
            await app.StopAsync();await app.DisposeAsync();
        }
    }
}
