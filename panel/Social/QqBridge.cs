using System.Collections.Concurrent;
using System.Net.WebSockets;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using System.Text.RegularExpressions;
using System.Threading.Channels;

namespace QPet.Social;

internal sealed class QqBridge : IAsyncDisposable
{
    private readonly Func<SocialSettings> settings;
    private readonly Func<Incoming,CancellationToken,Task<SocialPlan>> decide;
    private readonly Func<string,string,bool> wasSelf;
    private readonly Action<string,string,string> acknowledge;
    private readonly Action<Incoming,SocialPlan> finishRound;
    private readonly CancellationTokenSource stop=new();
    private readonly SemaphoreSlim send=new(1,1);
    private readonly object gate=new();
    // Guarded by gate: accepting is false once a socket goes down, so no new request outlives its fail-fast sweep.
    private readonly ConcurrentDictionary<string,(string Scope,string Text,TaskCompletionSource<bool> Ack)> pending=new();
    private bool accepting;
    // One bounded sequential lane per scope: a slow group never delays another scope.
    private readonly ConcurrentDictionary<string,Lane> lanes=new();
    private readonly ConcurrentDictionary<string,long> seenPokes=new();
    private readonly Task runner;
    private ClientWebSocket? socket;
    private CancellationTokenSource? current;
    private volatile string status="未连接";
    internal string Status=>status;
    internal bool Ready=>socket?.State==WebSocketState.Open;
    // The only sticker ids an agent may request; each maps to art-stickers/{id}.png. Label = "[sticker:{id}]".
    private static readonly string[] Stickers=["doze","stretch","coffee","inspect","snack","blush","cube","surprise"];
    private const int LaneCapacity=64,PokeMemory=512,PokeWindowSeconds=600;
    private static readonly Regex NameJunk=new(@"\[CQ:[^\]]*\]|[\p{C}\[\]<>]",RegexOptions.CultureInvariant);

    internal QqBridge(Func<SocialSettings> settings,Func<Incoming,CancellationToken,Task<SocialPlan>> decide,Func<string,string,bool> wasSelf,Action<string,string,string> acknowledge,Action<Incoming,SocialPlan> finishRound)
    {this.settings=settings;this.decide=decide;this.wasSelf=wasSelf;this.acknowledge=acknowledge;this.finishRound=finishRound;runner=Task.Run(RunAsync);}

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
    private static string Id(JsonElement obj,string name)=>obj.ValueKind==JsonValueKind.Object&&obj.TryGetProperty(name,out var v)&&v.ValueKind is JsonValueKind.Number or JsonValueKind.String ? v.ToString() : "";

    private async Task RunAsync()
    {
        using var http=new HttpMessageInvoker(new SocketsHttpHandler{UseProxy=false,UseCookies=false,AllowAutoRedirect=false,ConnectTimeout=TimeSpan.FromSeconds(3)});
        while(!stop.IsCancellationRequested){
            var cfg=settings();
            if(!cfg.QqEnabled){status="已关闭";await Task.Delay(600,stop.Token);continue;}
            using var ws=new ClientWebSocket();using var lifetime=CancellationTokenSource.CreateLinkedTokenSource(stop.Token);current=lifetime;
            var ct=lifetime.Token;
            // Receive must keep draining action ACKs even while model calls are outstanding.
            var inbox=Channel.CreateBounded<Incoming>(new BoundedChannelOptions(256){SingleReader=true,SingleWriter=true,FullMode=BoundedChannelFullMode.DropOldest});
            Task? consumer=null;
            try{
                status="正在连接";var key=Environment.GetEnvironmentVariable("Q_PET_ONEBOT_TOKEN");
                if(!string.IsNullOrWhiteSpace(key))ws.Options.SetRequestHeader("Authorization","Bearer "+key);
                using(var handshake=CancellationTokenSource.CreateLinkedTokenSource(ct)){handshake.CancelAfter(5000);await ws.ConnectAsync(new Uri(cfg.Gateway),http,handshake.Token);}
                socket=ws;status="OneBot 已连接";
                lock(gate){pending.Clear();accepting=true;}
                consumer=ConsumeAsync(inbox.Reader,ct);
                var buffer=new byte[64*1024];
                while(ws.State==WebSocketState.Open&&!ct.IsCancellationRequested){
                    int offset=0;ValueWebSocketReceiveResult received;
                    do{
                        if(offset==buffer.Length)throw new InvalidDataException("OneBot 消息过大");
                        received=await ws.ReceiveAsync(buffer.AsMemory(offset),ct);offset+=received.Count;
                    }while(!received.EndOfMessage&&received.MessageType!=WebSocketMessageType.Close);
                    if(received.MessageType==WebSocketMessageType.Close)break;
                    if(received.MessageType!=WebSocketMessageType.Text)continue;
                    Incoming? input;
                    try{using var doc=JsonDocument.Parse(buffer.AsMemory(0,offset));input=Decode(doc.RootElement,settings());}
                    catch(JsonException){continue;}
                    if(input is not null)inbox.Writer.TryWrite(input);
                    if(consumer.IsFaulted)await consumer;
                }
            }catch(Exception e) when(e is WebSocketException or HttpRequestException or IOException or InvalidDataException or OperationCanceledException or InvalidOperationException){status="网关离线，等待重连";}
            finally{
                socket=null;current=null;
                lock(gate){
                    accepting=false;
                    foreach(var p in pending)if(pending.TryRemove(p.Key,out var wait))wait.Ack.TrySetResult(false);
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
            if(ok&&e.TryGetProperty("data",out var data)&&data.ValueKind==JsonValueKind.Object){var sent=Id(data,"message_id");if(sent.Length>0)acknowledge(request.Scope,sent,request.Text);}
            request.Ack.TrySetResult(ok);return null;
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
        string text=chain.Text,quote=chain.Quote??"";bool mine=quote.Length>0&&wasSelf(scope,quote);
        return new(scope,id,who,text,direct,chain.Addressed,mine,quote.Length>0&&!mine,quote.Length>0?quote:null,TimeOf(e),chain.MentionsOther,false,DisplayName(e,direct));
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
        return new(scope,id,who,"[戳一戳]",direct,true,false,false,null,at,false,true,DisplayName(e,direct));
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
                foreach(var line in plan.Lines){if(!await SendLineAsync(m.Scope,line,ct)){delivered=false;break;}if(plan.Lines.Count>1)await Task.Delay(220,ct);}
                if(delivered&&plan.Watched){finishRound(m,plan);if(plan.Sticker is {} sticker)await SendStickerAsync(m.Scope,sticker,ct);}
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

    internal async Task<bool> SendLineAsync(string scope,SocialLine line,CancellationToken ct)
    {
        var cfg=settings();var ws=socket;
        string target=Target(scope,cfg,out bool dm);
        if(ws?.State!=WebSocketState.Open||!ScopeAllowed(cfg,target,dm))return false;
        var segments=new List<object>();
        if(line.ReplyTo is {Length:>0 and <=20} id&&long.TryParse(id,out _))segments.Add(new{type="reply",data=new{id}});
        segments.Add(new{type="text",data=new{text=line.Text}});
        var args=new Dictionary<string,object>{{dm?"user_id":"group_id",target},{"message",segments}};
        return await DispatchAsync(dm,args,line.Text,scope,ws,cfg,ct);
    }

    // Fixed stickers only: one standalone image segment built from AppContext.BaseDirectory/art-stickers/{id}.png.
    // No path, URL or file content comes from the caller; only the label is recorded, exactly like a text line.
    internal async Task<bool> SendStickerAsync(string scope,string gesture,CancellationToken ct)
    {
        var cfg=settings();
        string target=Target(scope,cfg,out bool dm);
        if(!cfg.QqStickers||!Stickers.Contains(gesture,StringComparer.Ordinal)||!ScopeAllowed(cfg,target,dm))return false;
        byte[] bytes;
        try{bytes=await File.ReadAllBytesAsync(Path.Combine(AppContext.BaseDirectory,"art-stickers",gesture+".png"),ct);}
        catch(Exception e)when(e is IOException or UnauthorizedAccessException){return false;}
        if(bytes.Length<8||bytes.Length>1024*1024||!bytes.AsSpan(0,8).SequenceEqual(new byte[]{0x89,0x50,0x4E,0x47,0x0D,0x0A,0x1A,0x0A}))return false;
        var args=new Dictionary<string,object>{{dm?"user_id":"group_id",target},{"message",new object[]{new{type="image",data=new{file="base64://"+Convert.ToBase64String(bytes)}}}}};
        var ws=socket;
        if(ws?.State!=WebSocketState.Open)return false;
        return await DispatchAsync(dm,args,"[sticker:"+gesture+"]",scope,ws,cfg,ct);
    }

    private async Task<bool> DispatchAsync(bool dm,Dictionary<string,object> args,string label,string scope,WebSocket ws,SocialSettings cfg,CancellationToken ct)
    {
        if(ct.IsCancellationRequested)return false;
        var ack=new TaskCompletionSource<bool>(TaskCreationOptions.RunContinuationsAsynchronously);
        string echo;
        lock(gate){
            if(!accepting||ws!=socket)return false;
            echo=Guid.NewGuid().ToString("N");pending[echo]=(scope,label,ack);
        }
        try{
            var pkt=JsonSerializer.SerializeToUtf8Bytes(new{action=dm?"send_private_msg":"send_group_msg",@params=args,echo});
            await send.WaitAsync(ct);try{
                var live=settings();var original=Target(scope,cfg,out _);
                if(!ScopeAllowed(live,original,dm)||Target(scope,live,out _)!=original||ws!=socket||ct.IsCancellationRequested)return false;
                await ws.SendAsync(pkt.AsMemory(),WebSocketMessageType.Text,true,ct);
            }finally{send.Release();}
            try{return await ack.Task.WaitAsync(TimeSpan.FromSeconds(6),ct);}
            catch(TimeoutException){status="发送未获确认";return false;}   // unknown outcome: the caller must not resend
        }catch(WebSocketException){return false;}
        finally{if(pending.TryRemove(echo,out var gone))gone.Ack.TrySetResult(false);}
    }

    public async ValueTask DisposeAsync(){stop.Cancel();Reconnect();try{await runner;}catch(OperationCanceledException){}catch(Exception){status="QQ 网关已停止";}stop.Dispose();send.Dispose();}
}
