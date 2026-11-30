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
