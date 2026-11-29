using System.Net;
using System.Net.Sockets;
using System.Net.WebSockets;
using System.Text.Json;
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
    }

    private static object Heartbeat(bool online)=>new{
        post_type="meta_event",meta_event_type="heartbeat",self_id=90001,time=1,
        status=new{online,good=online},interval=30000};

    private static ValueTask SendAsync(WebSocket socket,object value)=>
        socket.SendAsync(JsonSerializer.SerializeToUtf8Bytes(value).AsMemory(),WebSocketMessageType.Text,true,CancellationToken.None);

    private sealed class Gateway : IAsyncDisposable
    {
        private readonly WebApplication app;
        private int requests,badCredentials,textFrames;
        internal int Requests=>Volatile.Read(ref requests);
        internal int BadCredentials=>Volatile.Read(ref badCredentials);
        internal int TextFrames=>Volatile.Read(ref textFrames);
        internal string Url{get;private set;}="";
        internal Channel<WebSocket> Connections{get;}=Channel.CreateUnbounded<WebSocket>();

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
                    var frame=await socket.ReceiveAsync(buffer.AsMemory(),context.RequestAborted);
                    if(frame.MessageType==WebSocketMessageType.Close)break;
                    if(frame.MessageType==WebSocketMessageType.Text)Interlocked.Increment(ref textFrames);
                }
            }catch(Exception error)when(error is WebSocketException or IOException or OperationCanceledException){}
        }

        public async ValueTask DisposeAsync()
        {
            Connections.Writer.TryComplete();
            await app.StopAsync();await app.DisposeAsync();
        }
    }
}
