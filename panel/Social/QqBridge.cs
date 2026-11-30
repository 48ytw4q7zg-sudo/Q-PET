using System.Collections.Concurrent;
using System.Net;
using System.Net.Sockets;
using System.Net.WebSockets;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using System.Text.Json.Nodes;
using System.Text.RegularExpressions;
using System.Threading.Channels;

namespace QPet.Social;

internal sealed record QqActionReceipt(string Action,string Status,string? MessageId=null,string? FileId=null,string? Name=null)
{
    internal bool Confirmed=>Status=="sent"&&(Action is "upload_group_file" or "upload_private_file"?
        QqBridge.FileReceiptId(FileId):Action is "send_group_msg" or "send_private_msg"&&QqBridge.MessageReceiptId(MessageId));
}
internal sealed record QqSendResult(bool Sent,string? MessageId,string Status,IReadOnlyList<QqActionReceipt>? Receipts=null);
internal sealed record QqSendReceipt(string AccountId,string TargetId,bool Direct,string Scope,string MessageId,string Text);

internal sealed class QqBridge : IAsyncDisposable
{
    private readonly Func<SocialSettings> settings;
    private readonly Func<Incoming,CancellationToken,Task<SocialPlan>> decide;
    private readonly Func<string,string,bool> wasSelf;
    private readonly Action<string,string,string> acknowledge;
    private readonly Action<QqSendReceipt>? confirmed;
    private readonly Func<string,string,string,string,bool>? scopedWasSelf;
    private readonly Action<Incoming,SocialPlan> finishRound;
    private readonly Func<string?>? tokenProvider;
    private readonly Action<JsonElement,SocialSettings,CancellationToken,Func<bool>>? nativeEvent;
    private readonly CancellationTokenSource stop=new();
    private readonly SemaphoreSlim send=new(1,1);
    private readonly object gate=new();
    // Guarded by gate: accepting is false once a socket goes down, so no new request outlives its fail-fast sweep.
    private sealed record Pending(string Scope,string Text,string AccountId,string TargetId,bool Direct,string Action,string? FileName,TaskCompletionSource<QqSendResult> Ack);
    private readonly ConcurrentDictionary<string,Pending> pending=new();
    private bool accepting;
    // One bounded sequential lane per scope: a slow group never delays another scope.
    private readonly ConcurrentDictionary<string,Lane> lanes=new();
    private readonly ConcurrentDictionary<string,long> seenPokes=new();
    private readonly Task runner;
    private ClientWebSocket? socket;
    private CancellationTokenSource? current;
    private volatile string status="未连接";
    private volatile bool protocolReady;
    private volatile bool accountHealthy=true;
    private volatile string connectedAccount="";
    internal string Status=>status;
    internal string ConnectedAccount=>connectedAccount;
    internal bool Ready=>protocolReady&&accountHealthy&&socket?.State==WebSocketState.Open;
    // The only sticker ids an agent may request; each maps to art-stickers/{id}.png. Label = "[sticker:{id}]".
    private static readonly string[] Stickers=["doze","stretch","coffee","inspect","snack","blush","cube","surprise"];
    private const int LaneCapacity=64,PokeMemory=512,PokeWindowSeconds=600;
    private static readonly Regex NameJunk=new(@"\[CQ:[^\]]*\]|[\p{C}\[\]<>]",RegexOptions.CultureInvariant);

    internal QqBridge(Func<SocialSettings> settings,Func<Incoming,CancellationToken,Task<SocialPlan>> decide,Func<string,string,bool> wasSelf,Action<string,string,string> acknowledge,Action<Incoming,SocialPlan> finishRound,Func<string?>? tokenProvider=null,Action<QqSendReceipt>? confirmed=null,Func<string,string,string,string,bool>? scopedWasSelf=null,Action<JsonElement,SocialSettings,CancellationToken,Func<bool>>? nativeEvent=null)
    {this.settings=settings;this.decide=decide;this.wasSelf=wasSelf;this.acknowledge=acknowledge;this.finishRound=finishRound;this.tokenProvider=tokenProvider;this.confirmed=confirmed;this.scopedWasSelf=scopedWasSelf;this.nativeEvent=nativeEvent;runner=Task.Run(RunAsync);}

    private sealed class Lane
    {
        // Overflow drops the oldest queued input; the per-scope order of what remains is kept.
        private readonly Channel<Incoming> box=Channel.CreateBounded<Incoming>(new BoundedChannelOptions(LaneCapacity){SingleReader=true,SingleWriter=true,FullMode=BoundedChannelFullMode.DropOldest});
        internal CancellationTokenSource? Life{get;set;}
        internal Task Worker=Task.CompletedTask;
        internal ChannelWriter<Incoming> Writer=>box.Writer;
        internal ChannelReader<Incoming> Reader=>box.Reader;
    }

    internal void Reconnect(){try{current?.Cancel();}catch(ObjectDisposedException){}}
    internal static bool ValidEndpoint(string value)=>Uri.TryCreate(value,UriKind.Absolute,out var u)&&u.Scheme is "ws" or "wss"&&u.IdnHost is "127.0.0.1" or "[::1]" or "::1"&&u.Port>0&&u.UserInfo.Length==0&&u.Query.Length==0&&u.Fragment.Length==0;
    internal static bool AccountId(string? id)=>id is {Length:>=1 and <=20}&&id.All(char.IsAsciiDigit)&&id!="0";
    internal static bool MessageReceiptId(string? id)=>long.TryParse(id,out var number)&&number!=0;
    internal static bool FileReceiptId(string? id)=>id is {Length:>0 and <=512}&&!string.IsNullOrWhiteSpace(id)&&!id.Any(char.IsControl);
    private static string Id(JsonElement obj,string name)=>obj.ValueKind==JsonValueKind.Object&&obj.TryGetProperty(name,out var v)&&v.ValueKind is JsonValueKind.Number or JsonValueKind.String ? v.ToString() : "";

    private sealed class GatewayConfigurationException(string message):IOException(message);
    private string? Token()
    {
        string? key;
        try{key=tokenProvider?.Invoke()??Environment.GetEnvironmentVariable("Q_PET_ONEBOT_TOKEN");}
        catch(Exception e)when(e is IOException or UnauthorizedAccessException or PlatformNotSupportedException or System.Security.SecurityException)
        {throw new GatewayConfigurationException("无法读取 OneBot Token，请重新保存令牌或检查环境变量");}
        key=key?.Trim();
        if(string.IsNullOrEmpty(key))return null;
        if(key.Length>2048||key.Any(c=>c<'!'||c>'~'))
            throw new GatewayConfigurationException("OneBot Token 格式无效，请填写不含空白或换行的单行令牌");
        return key;
    }

    private static string ConnectionFailure(Exception error,HttpStatusCode httpStatus,bool connected)
    {
        if(error is GatewayConfigurationException)return error.Message;
        var code=(int)httpStatus;
        if(!connected&&code is >=100 and <=599 && code!=101)return code switch{
            401=>"网关鉴权失败（HTTP 401），请核对 OneBot Token；等待重连",
            403=>"网关拒绝访问（HTTP 403），请核对 OneBot Token 和网关权限；等待重连",
            404=>"网关路径不存在（HTTP 404），请核对正向 WebSocket 地址，通常使用 /；等待重连",
            200=>"该端口未提供 WebSocket 握手（HTTP 200），请核对 OneBot 服务端口；等待重连",
            _=>$"WebSocket 握手失败（HTTP {code}），请核对正向网关地址；等待重连"};
        for(Exception? cause=error;cause is not null;cause=cause.InnerException)
            if(cause is SocketException socketError)return socketError.SocketErrorCode switch{
                SocketError.ConnectionRefused=>"网关端口拒绝连接，请启动并启用正向 WebSocket 服务器；等待重连",
                SocketError.TimedOut=>"网关连接超时，请检查服务与端口；等待重连",
                SocketError.HostUnreachable or SocketError.NetworkUnreachable=>"无法到达本机网关地址，请检查服务监听地址；等待重连",
                _=>"网关网络连接中断；等待重连"};
        if(error is OperationCanceledException)return connected?
            "网关连接失去响应，可能是心跳超时或连接中断；等待重连":"网关握手超时，请检查正向 WebSocket 服务与端口；等待重连";
        if(error is InvalidDataException)return "网关事件超过 64 KiB，已断开并等待重连";
        if(error is ArgumentException)return "网关地址或令牌格式无效，请检查连接设置";
        return connected?"网关连接中断；等待重连":"无法建立 WebSocket 连接，请检查正向网关地址与服务；等待重连";
    }

    private static bool OneBotEvent(JsonElement value)
    {
        if(value.ValueKind!=JsonValueKind.Object||!AccountId(Id(value,"self_id")))return false;
        return Id(value,"post_type") switch{
            "message" or "message_sent"=>Id(value,"message_type") is "private" or "group" &&
                value.TryGetProperty("message",out var message)&&message.ValueKind is JsonValueKind.Array or JsonValueKind.String,
            "notice"=>Id(value,"notice_type").Length>0,
            "request"=>Id(value,"request_type") is "friend" or "group",
            "meta_event"=>Id(value,"meta_event_type") switch{
                "lifecycle"=>Id(value,"sub_type") is "connect" or "enable" or "disable",
                "heartbeat"=>value.TryGetProperty("status",out var health)&&health.ValueKind==JsonValueKind.Object,
                _=>false},
            _=>false};
    }

    private void ObserveProtocol(JsonElement value)
    {
        if(!OneBotEvent(value))return;
        connectedAccount=Id(value,"self_id");
        bool first=!protocolReady;
        protocolReady=true;
        if(Id(value,"post_type")=="meta_event"&&Id(value,"meta_event_type")=="lifecycle"){
            accountHealthy=Id(value,"sub_type")!="disable";
            status=accountHealthy?"OneBot v11 已连接":"OneBot 网关报告已停用，等待恢复";
        }else if(Id(value,"post_type")=="meta_event"&&Id(value,"meta_event_type")=="heartbeat"&&value.TryGetProperty("status",out var health)){
            var offline=health.TryGetProperty("online",out var online)&&online.ValueKind==JsonValueKind.False;
            var unhealthy=health.TryGetProperty("good",out var good)&&good.ValueKind==JsonValueKind.False;
            accountHealthy=!offline&&!unhealthy;
            status=offline?"OneBot 网关已接通，但 QQ 账号离线，请检查 LLBot 登录状态":
                unhealthy?"OneBot 网关已接通，但网关报告状态异常":"OneBot v11 已连接";
        }else if(first||Id(value,"post_type") is "message" or "message_sent"){
            accountHealthy=true;status="OneBot v11 已连接";
        }
    }

    private async Task RunAsync()
    {
        using var http=new HttpMessageInvoker(new SocketsHttpHandler{UseProxy=false,UseCookies=false,AllowAutoRedirect=false,ConnectTimeout=TimeSpan.FromSeconds(3)});
        bool retrying=false;string lastGateway="";
        while(!stop.IsCancellationRequested){
            var cfg=settings();
            if(!cfg.QqEnabled){status="已关闭";retrying=false;await Task.Delay(600,stop.Token);continue;}
            using var ws=new ClientWebSocket();using var lifetime=CancellationTokenSource.CreateLinkedTokenSource(stop.Token);current=lifetime;
            var ct=lifetime.Token;
            // Receive must keep draining action ACKs even while model calls are outstanding.
            var inbox=Channel.CreateBounded<Incoming>(new BoundedChannelOptions(256){SingleReader=true,SingleWriter=true,FullMode=BoundedChannelFullMode.DropOldest});
            Task? consumer=null;bool connected=false,handshakeTimedOut=false;
            string nativeAccount="";int nativeEpoch=0;
            try{
                if(!retrying||lastGateway!=cfg.Gateway)status="正在连接";
                lastGateway=cfg.Gateway;
                if(!ValidEndpoint(cfg.Gateway))throw new GatewayConfigurationException("网关地址须为本机 ws:// 或 wss:// 地址，且不能在地址中填写令牌");
                var endpoint=new Uri(cfg.Gateway);
                if(endpoint.AbsolutePath.TrimEnd('/') is "/api" or "/event")
                    throw new GatewayConfigurationException("Q-PET 需要同时收发的正向 WebSocket 接口，请使用 /，不要使用 /api 或 /event");
                var key=Token();
                if(key is not null)ws.Options.SetRequestHeader("Authorization","Bearer "+key);
                ws.Options.CollectHttpResponseDetails=true;
                ws.Options.KeepAliveInterval=TimeSpan.FromSeconds(20);
                ws.Options.KeepAliveTimeout=TimeSpan.FromSeconds(10);
                using(var handshake=CancellationTokenSource.CreateLinkedTokenSource(ct)){handshake.CancelAfter(5000);
                    try{await ws.ConnectAsync(new Uri(cfg.Gateway),http,handshake.Token);}
                    catch when(handshake.IsCancellationRequested&&!ct.IsCancellationRequested){handshakeTimedOut=true;throw;}}
                connected=true;retrying=false;protocolReady=false;accountHealthy=true;connectedAccount="";
                socket=ws;status="WebSocket 已握手，等待 OneBot v11 事件确认";
                lock(gate){pending.Clear();accepting=true;}
                consumer=ConsumeAsync(inbox.Reader,ct);
                var buffer=new byte[64*1024];
                while(ws.State==WebSocketState.Open&&!ct.IsCancellationRequested){
                    int offset=0;ValueWebSocketReceiveResult received;
                    do{
                        if(offset==buffer.Length)throw new InvalidDataException("OneBot 消息过大");
                        received=await ws.ReceiveAsync(buffer.AsMemory(offset),ct);offset+=received.Count;
                    }while(!received.EndOfMessage&&received.MessageType!=WebSocketMessageType.Close);
                    if(received.MessageType==WebSocketMessageType.Close){
                        status=ws.CloseStatus is {} close?$"网关关闭了连接（代码 {(int)close}）；等待重连":"网关关闭了连接；等待重连";
                        retrying=true;break;
                    }
                    if(received.MessageType!=WebSocketMessageType.Text){if(!protocolReady)status="网关返回非文本数据，请核对 OneBot v11 正向 WebSocket 端口";continue;}
                    Incoming? input;
                    try{
                        using var doc=JsonDocument.Parse(buffer.AsMemory(0,offset));
                        ObserveProtocol(doc.RootElement);
                        if(!protocolReady)status="网关返回的事件不符合 OneBot v11，请核对正向 WebSocket 端口";
                        var currentSettings=settings();
                        input=Decode(doc.RootElement,currentSettings);
                        // Native plug-in ingress is bound separately from the legacy
                        // display/transport account, which can change on any frame.
                        // Only a control frame on this bearer-authenticated socket
                        // establishes the native event account; a message never can.
                        var raw=doc.RootElement;
                        if(nativeEvent is not null&&key is not null){
                            var self=Id(raw,"self_id");
                            if(Id(raw,"post_type")=="meta_event"&&OneBotEvent(raw)){
                                var control=Id(raw,"meta_event_type");
                                if(control is "lifecycle" or "heartbeat"){
                                    var confirmed=Ready?self:"";
                                    if(confirmed!=Volatile.Read(ref nativeAccount)){
                                        Interlocked.Increment(ref nativeEpoch);
                                        Volatile.Write(ref nativeAccount,confirmed);
                                    }
                                }
                            }
                            if(Ready&&self.Length>0&&self==Volatile.Read(ref nativeAccount)){
                                var epoch=Volatile.Read(ref nativeEpoch);
                                nativeEvent(raw,currentSettings,ct,()=>Ready&&ReferenceEquals(socket,ws)&&epoch==Volatile.Read(ref nativeEpoch));
                            }
                        }
                    }
                    catch(JsonException){if(!protocolReady)status="网关返回无效 JSON，请核对 OneBot v11 正向 WebSocket 端口";continue;}
                    if(input is not null)inbox.Writer.TryWrite(input);
                    if(consumer.IsFaulted)await consumer;
                }
                if(ct.IsCancellationRequested){status=stop.IsCancellationRequested?"QQ 网关已停止":settings().QqEnabled?"正在重新连接":"已关闭";retrying=false;}
                else if(!retrying){status="网关连接已结束；等待重连";retrying=true;}
            }catch(OperationCanceledException)when(ct.IsCancellationRequested){
                status=stop.IsCancellationRequested?"QQ 网关已停止":settings().QqEnabled?"正在重新连接":"已关闭";retrying=false;
            }catch(Exception e) when(e is WebSocketException or HttpRequestException or IOException or InvalidDataException or OperationCanceledException or InvalidOperationException or ArgumentException){
                // A handshake that hit our own five-second limit is a timeout even if the platform surfaces it as a socket error.
                status=!connected&&handshakeTimedOut?"网关握手超时，请检查正向 WebSocket 服务与端口；等待重连":ConnectionFailure(e,ws.HttpStatusCode,connected);retrying=true;
            }
            finally{
                protocolReady=false;connectedAccount="";socket=null;current=null;
                lock(gate){
                    accepting=false;
                    foreach(var p in pending)if(pending.TryRemove(p.Key,out var wait))wait.Ack.TrySetResult(new(false,null,"unknown"));
                }
                lifetime.Cancel();inbox.Writer.TryComplete();
                if(consumer is not null){try{await consumer;}catch(OperationCanceledException){}catch(WebSocketException){}catch(IOException){}}
            }
            if(!stop.IsCancellationRequested)await Task.Delay(1500,stop.Token);
        }
    }

    private static DateTimeOffset TimeOf(JsonElement e)
    {
        var at=DateTimeOffset.UtcNow;
        if(long.TryParse(Id(e,"time"),out var unix)&&unix is >0 and <253402300800)at=DateTimeOffset.FromUnixTimeSeconds(unix);
        return at;
    }

    // Display only. Account ids stay internal for authorization; never a source of identity.
    private static string DisplayName(JsonElement e,bool direct)
    {
        if(direct||!e.TryGetProperty("sender",out var s)||s.ValueKind!=JsonValueKind.Object)return "";
        string name=Id(s,"card") is {Length:>0} card?card:Id(s,"nickname");
        name=NameJunk.Replace(name,"").Trim();
        return name.Length<=24?name:name[..24];
    }

    private static string ScopeOf(string kind,string who,string group,string ownerQq)=>kind=="private"?who==ownerQq?"owner":"":"qq-group:"+group;

    private Incoming? Decode(JsonElement e,SocialSettings cfg)
    {
        if(e.ValueKind!=JsonValueKind.Object)return null;
        string echo=Id(e,"echo");
        if(echo.Length>0&&pending.TryRemove(echo,out var request)){
            bool ok=Id(e,"status")=="ok"&&Id(e,"retcode")=="0";
            bool upload=request.Action is "upload_group_file" or "upload_private_file";
            string? sent=null,fileId=null;
            if(ok&&e.TryGetProperty("data",out var data)&&data.ValueKind==JsonValueKind.Object){
                if(upload&&FileReceiptId(Id(data,"file_id")))fileId=Id(data,"file_id");
                if(!upload&&MessageReceiptId(Id(data,"message_id")))sent=Id(data,"message_id");
            }
            if(sent is not null){
                acknowledge(request.Scope,sent,request.Text);
                confirmed?.Invoke(new(request.AccountId,request.TargetId,request.Direct,request.Scope,sent,request.Text));
            }
            bool delivered=upload?fileId is not null:sent is not null;
            // Async acceptance and malformed/empty acknowledgements are not proof
            // of either delivery or failure. Never retry them as a new send.
            string outcome=delivered?"sent":Id(e,"status")=="failed"?"failed":"unknown";
            request.Ack.TrySetResult(new(delivered,sent,outcome,[new(request.Action,outcome,sent,fileId,request.FileName)]));return null;
        }
        string self=Id(e,"self_id"),who=Id(e,"user_id"),group=Id(e,"group_id");
        if(who==self||!AccountId(who)||!AccountId(self))return null;   // own account and anything it sent
        if(Id(e,"post_type")=="notice")return DecodePoke(e,cfg,self,who,group);
        if(Id(e,"post_type")!="message")return null;                  // includes message_sent echoes
        var kind=Id(e,"message_type");string id=Id(e,"message_id");
        if(id.Length is 0 or >80||kind is not ("group" or "private"))return null;
        bool direct=kind=="private";
        if(direct?who!=cfg.OwnerQq:!cfg.Groups.Contains(group,StringComparer.Ordinal))return null;
        string scope=ScopeOf(kind,who,group,cfg.OwnerQq);
        if(scope.Length==0||!e.TryGetProperty("message",out var m))return null;
        var chain=new OneBotChain(m,self);
        string text=chain.Text,quote=chain.Quote??"";bool mine=quote.Length>0&&
            (scopedWasSelf?.Invoke(self,direct?who:group,scope,quote)??wasSelf(scope,quote));
        return new Incoming(scope,id,who,text,direct,chain.Addressed,mine,quote.Length>0&&!mine,quote.Length>0?quote:null,TimeOf(e),chain.MentionsOther,false,DisplayName(e,direct))
            {AccountId=self,Segments=m.Clone()};
    }

    // A poke that reaches the account itself becomes one synthetic addressed message. No OneBot call is made for it.
    private Incoming? DecodePoke(JsonElement e,SocialSettings cfg,string self,string who,string group)
    {
        if(!cfg.QqPoke||Id(e,"notice_type")!="notify"||Id(e,"sub_type")!="poke"||Id(e,"target_id")!=self)return null;
        bool direct=group.Length==0;
        if(direct?who!=cfg.OwnerQq:!cfg.Groups.Contains(group,StringComparer.Ordinal))return null;
        string scope=ScopeOf(direct?"private":"group",who,group,cfg.OwnerQq);
        if(scope.Length==0)return null;
        var at=TimeOf(e);
        // Stable across reconnect replays and duplicate events, so the parent's id dedup also applies.
        string id="poke-"+Convert.ToHexString(SHA256.HashData(Encoding.UTF8.GetBytes(self+"\n"+scope+"\n"+who+"\n"+at.ToUnixTimeSeconds())))[..32];
        long now=DateTimeOffset.UtcNow.ToUnixTimeSeconds();
        lock(seenPokes){
            if(seenPokes.TryGetValue(id,out var seenAt)&&now-seenAt<PokeWindowSeconds)return null;
            seenPokes[id]=now;
            if(seenPokes.Count>PokeMemory)foreach(var entry in seenPokes.OrderBy(p=>p.Value).Take(seenPokes.Count-PokeMemory))seenPokes.TryRemove(entry.Key,out _);
        }
        return new Incoming(scope,id,who,"[戳一戳]",direct,true,false,false,null,at,false,true,DisplayName(e,direct)){AccountId=self};
    }

    private async Task ConsumeAsync(ChannelReader<Incoming> reader,CancellationToken ct)
    {
        try{
            await foreach(var m in reader.ReadAllAsync(ct)){
                // Scope allowlist is checked again at dequeue time: a scope switched off is not answered.
                var cfg=settings();
                string group=m.Scope.StartsWith("qq-group:",StringComparison.Ordinal)?m.Scope[9..]:"";
                if(!cfg.QqEnabled||(m.Scope=="owner"?m.Speaker!=cfg.OwnerQq:!cfg.Groups.Contains(group,StringComparer.Ordinal)))continue;
                if(!lanes.TryGetValue(m.Scope,out var lane)){
                    lane=new Lane{Life=CancellationTokenSource.CreateLinkedTokenSource(ct)};
                    lane.Worker=Task.Run(()=>LaneLoopAsync(lane),ct);
                    lanes[m.Scope]=lane;
                }
                lane.Writer.TryWrite(m);
            }
        }finally{
            foreach(var l in lanes.Values){l.Life!.Cancel();l.Writer.TryComplete();}
            foreach(var l in lanes.Values){try{await l.Worker;}catch(OperationCanceledException){}catch(Exception){status="本机社交数据需要检查";}l.Life!.Dispose();}
            lanes.Clear();
        }
    }

    private async Task LaneLoopAsync(Lane lane)
    {
        var ct=lane.Life!.Token;
        await foreach(var m in lane.Reader.ReadAllAsync(ct)){
            try {
                var cfg=settings();if(!cfg.QqEnabled||m.Direct&&m.Speaker!=cfg.OwnerQq)continue;
                var plan=await decide(m,ct);
                if(ct.IsCancellationRequested||m.Direct&&settings().OwnerQq!=m.Speaker)continue;
                var delivered=true;
                foreach(var line in plan.Lines){if(!await SendLineAsync(m.Scope,line,ct,m.AccountId,m.Direct?m.Speaker:m.Scope[9..])){delivered=false;break;}if(plan.Lines.Count>1)await Task.Delay(220,ct);}
                if(delivered&&plan.Watched){finishRound(m,plan);if(plan.Sticker is {} sticker)await SendStickerAsync(m.Scope,sticker,ct,m.AccountId,m.Direct?m.Speaker:m.Scope[9..]);}
            }catch(OperationCanceledException)when(ct.IsCancellationRequested){break;}
            // A fault is confined to this one input; no content is written anywhere.
            catch(Exception e)when(e is not (OutOfMemoryException or StackOverflowException)){status="本机社交数据需要检查";}
        }
    }

    private static string Target(string scope,SocialSettings cfg,out bool dm)
    {
        dm=scope=="owner";
        return dm?cfg.OwnerQq:scope.StartsWith("qq-group:",StringComparison.Ordinal)?scope[9..]:"";
    }

    private static bool ScopeAllowed(SocialSettings cfg,string target,bool dm)=>cfg.QqEnabled&&AccountId(target)&&(dm||cfg.Groups.Contains(target,StringComparer.Ordinal));

    internal async Task<bool> SendLineAsync(string scope,SocialLine line,CancellationToken ct,string? expectedAccount=null,string? expectedTarget=null)
    {
        var cfg=settings();var ws=socket;
        string target=Target(scope,cfg,out bool dm);
        if(!Ready||ws?.State!=WebSocketState.Open||!ScopeAllowed(cfg,target,dm)||
            expectedTarget is not null&&target!=expectedTarget)return false;
        var segments=new List<object>();
        if(line.ReplyTo is {Length:>0 and <=20} id&&long.TryParse(id,out _))segments.Add(new{type="reply",data=new{id}});
        segments.Add(new{type="text",data=new{text=line.Text}});
        var args=new Dictionary<string,object>{{dm?"user_id":"group_id",target},{"message",segments}};
        return (await DispatchAsync(dm,args,line.Text,scope,ws,cfg,ct,expectedAccount)).Sent;
    }

    // Fixed stickers only: one standalone image segment built from AppContext.BaseDirectory/art-stickers/{id}.png.
    // No path, URL or file content comes from the caller; only the label is recorded, exactly like a text line.
    internal async Task<bool> SendStickerAsync(string scope,string gesture,CancellationToken ct,string? expectedAccount=null,string? expectedTarget=null)
    {
        var cfg=settings();
        string target=Target(scope,cfg,out bool dm);
        if(!cfg.QqStickers||!Stickers.Contains(gesture,StringComparer.Ordinal)||!ScopeAllowed(cfg,target,dm)||
            expectedTarget is not null&&target!=expectedTarget)return false;
        byte[] bytes;
        try{bytes=await File.ReadAllBytesAsync(Path.Combine(AppContext.BaseDirectory,"art-stickers",gesture+".png"),ct);}
        catch(Exception e)when(e is IOException or UnauthorizedAccessException){return false;}
        if(bytes.Length<8||bytes.Length>1024*1024||!bytes.AsSpan(0,8).SequenceEqual(new byte[]{0x89,0x50,0x4E,0x47,0x0D,0x0A,0x1A,0x0A}))return false;
        var args=new Dictionary<string,object>{{dm?"user_id":"group_id",target},{"message",new object[]{new{type="image",data=new{file="base64://"+Convert.ToBase64String(bytes)}}}}};
        var ws=socket;
        if(!Ready||ws?.State!=WebSocketState.Open)return false;
        return (await DispatchAsync(dm,args,"[sticker:"+gesture+"]",scope,ws,cfg,ct,expectedAccount)).Sent;
    }

    // Cooperative output still uses the same authenticated connection and scope checks.
    // Filesystem paths are not a transport format: a plugin can send bounded inline
    // media or a web URL, but cannot make the QQ gateway upload arbitrary local files.
    internal async Task<QqSendResult> SendSegmentsAsync(string scope,JsonArray segments,string expectedAccount,CancellationToken ct,string? expectedTarget=null,Func<bool>? stillAllowed=null)
    {
        var cfg=settings();var ws=socket;
        string target=Target(scope,cfg,out bool dm);
        if(!Ready||ws?.State!=WebSocketState.Open||!ScopeAllowed(cfg,target,dm)||
            !AccountId(expectedAccount)||connectedAccount!=expectedAccount||expectedTarget is not null&&target!=expectedTarget)return new(false,null,"failed");
        if(!ValidSegments(segments,allowFiles:true))return new(false,null,"failed");
        var actions=new List<(string Action,Dictionary<string,object> Args,string Label,string? Name)>();
        var chain=new JsonArray();
        void Flush(){
            if(chain.Count==0)return;
            var label=string.Concat(chain.Select(s=>s?["type"]?.ToString()=="text"?s?["data"]?["text"]?.ToString():"["+s?["type"]?.ToString()+"]"));
            actions.Add((dm?"send_private_msg":"send_group_msg",new(){{dm?"user_id":"group_id",target},{"message",chain}},label,null));
            chain=new();
        }
        int total=0;
        // Validate the entire batch before any side effect. The orchestrator has
        // already downloaded public URLs safely; file actions only get bytes.
        foreach(var segment in segments){
            var type=segment!["type"]!.GetValue<string>();
            var payload=segment["data"]?["file"]?.ToString()??"";
            if(type is "image" or "record" or "video" or "file"&&payload.StartsWith("base64://",StringComparison.Ordinal)){
                var size=Convert.FromBase64String(payload[9..]).Length;
                if(size is <1 or >QPet.Integration.CooperationMedia.MaxBytes||(total+=size)>QPet.Integration.CooperationMedia.MaxTotalBytes)return new(false,null,"failed");
            }
            if(type!="file"){chain.Add(segment.DeepClone());continue;}
            if(!payload.StartsWith("base64://",StringComparison.Ordinal))return new(false,null,"failed");
            Flush();
            var name=QPet.Integration.CooperationMedia.Name(segment["data"]?["name"]?.GetValue<string>(),"file");
            actions.Add((dm?"upload_private_file":"upload_group_file",new(){{dm?"user_id":"group_id",target},{"file",payload},{"name",name}},"[file:"+name+"]",name));
        }
        Flush();
        var receipts=new List<QqActionReceipt>();
        string? lastMessage=null;
        foreach(var action in actions){
            var result=await DispatchAsync(dm,action.Args,action.Label,scope,ws,cfg,ct,expectedAccount,action.Action,action.Name,stillAllowed);
            receipts.AddRange(result.Receipts??[new(action.Action,result.Status,Name:action.Name)]);
            lastMessage=result.MessageId??lastMessage;
            if(!result.Sent)return new(false,lastMessage,receipts.Any(r=>r.Confirmed)?"unknown":result.Status,receipts.ToArray());
        }
        return new(true,lastMessage,"sent",receipts.ToArray());
    }

    internal static bool ValidSegments(JsonArray segments,bool allowFiles=false)
    {
        if(segments.Count is <1 or >64)return false;
        try{
            if(Encoding.UTF8.GetByteCount(segments.ToJsonString())>8*1024*1024)return false;
            foreach(var segment in segments){
                if(segment is not JsonObject item||item["data"] is not JsonObject data)return false;
                var type=item["type"]?.GetValue<string>();
                string Field(string name)=>data[name]?.ToString()??"";
                switch(type){
                    case "text":if(Field("text").Length is <1 or >12000)return false;break;
                    case "reply":if(Field("id").Length is <1 or >80||Field("id").Any(char.IsControl))return false;break;
                    case "at":if(!AccountId(Field("qq")))return false;break;
                    case "face":if(!int.TryParse(Field("id"),out var face)||face<0||face>100000)return false;break;
                    case "file" when allowFiles:
                    case "image":case "record":case "video":
                        if(type=="file"&&data["name"] is not null)_=data["name"]!.GetValue<string>();
                        var file=Field("file");
                        if(file.StartsWith("base64://",StringComparison.Ordinal)){
                            var body=file[9..];if(body.Length is <4 or >8000000)return false;
                            try{Convert.FromBase64String(body);}catch(FormatException){return false;}
                        }else if(!Uri.TryCreate(file,UriKind.Absolute,out var uri)||uri.Scheme is not ("https" or "http")||
                            uri.UserInfo.Length>0||uri.IsLoopback||uri.HostNameType==UriHostNameType.Unknown)return false;
                        // Only the declared payload fields cross the process boundary.
                        if(data.Any(pair=>pair.Key is not ("file" or "type" or "subType" or "cache" or "timeout") && !(type=="file"&&pair.Key=="name")))return false;
                        break;
                    default:return false;
                }
            }
            return true;
        }catch(InvalidOperationException){return false;}
    }

    private async Task<QqSendResult> DispatchAsync(bool dm,Dictionary<string,object> args,string label,string scope,WebSocket ws,SocialSettings cfg,CancellationToken ct,string? expectedAccount=null,string? action=null,string? fileName=null,Func<bool>? stillAllowed=null)
    {
        if(ct.IsCancellationRequested)return new(false,null,"failed");
        var account=expectedAccount??connectedAccount;
        if(!AccountId(account)||account!=connectedAccount)return new(false,null,"failed");
        var target=Target(scope,cfg,out _);
        action??=dm?"send_private_msg":"send_group_msg";
        bool upload=action is "upload_group_file" or "upload_private_file";
        QqSendResult Unconfirmed(string outcome)=>new(false,null,outcome,[new(action,outcome,Name:fileName)]);
        var ack=new TaskCompletionSource<QqSendResult>(TaskCreationOptions.RunContinuationsAsynchronously);
        string echo;
        lock(gate){
            if(!accepting||ws!=socket)return new(false,null,"failed");
            echo=Guid.NewGuid().ToString("N");pending[echo]=new(scope,label,account,target,dm,action,fileName,ack);
        }
        bool attempted=false;
        try{
            var pkt=JsonSerializer.SerializeToUtf8Bytes(new{action,@params=args,echo});
            await send.WaitAsync(ct);try{
                var live=settings();var original=Target(scope,cfg,out _);
                if(!Ready||!ScopeAllowed(live,original,dm)||Target(scope,live,out _)!=original||ws!=socket||ct.IsCancellationRequested||
                    connectedAccount!=account||stillAllowed?.Invoke()==false)return Unconfirmed("failed");
                attempted=true;
                await ws.SendAsync(pkt.AsMemory(),WebSocketMessageType.Text,true,ct);
            }finally{send.Release();}
            try{
                var result=await ack.Task.WaitAsync(TimeSpan.FromSeconds(upload?60:6),ct);
                return result.Receipts is null?Unconfirmed(result.Status):result;
            }
            catch(TimeoutException){status="发送未获确认";return Unconfirmed("unknown");}   // never blindly resend
        }catch(Exception e)when(e is WebSocketException or OperationCanceledException){return Unconfirmed(attempted?"unknown":"failed");}
        finally{if(pending.TryRemove(echo,out var gone))gone.Ack.TrySetResult(Unconfirmed(attempted?"unknown":"failed"));}
    }

    public async ValueTask DisposeAsync(){stop.Cancel();Reconnect();try{await runner;}catch(OperationCanceledException){}catch(Exception){status="QQ 网关已停止";}stop.Dispose();send.Dispose();}
}
