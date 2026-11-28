using System.Collections.Concurrent;
using System.Net.WebSockets;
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
    private readonly CancellationTokenSource stop=new();
    private readonly SemaphoreSlim send=new(1,1);
    private readonly ConcurrentDictionary<string,(string Scope,string Text,TaskCompletionSource<bool> Ack)> pending=new();
    private readonly Task runner;
    private ClientWebSocket? socket;
    private CancellationTokenSource? current;
    private volatile string status="未连接";
    internal string Status=>status;
    internal bool Ready=>socket?.State==WebSocketState.Open;
    internal QqBridge(Func<SocialSettings> settings,Func<Incoming,CancellationToken,Task<SocialPlan>> decide,Func<string,string,bool> wasSelf,Action<string,string,string> acknowledge)
    {this.settings=settings;this.decide=decide;this.wasSelf=wasSelf;this.acknowledge=acknowledge;runner=Task.Run(RunAsync);}
    internal void Reconnect(){try{current?.Cancel();}catch(ObjectDisposedException){}}
    internal static bool ValidEndpoint(string value)=>Uri.TryCreate(value,UriKind.Absolute,out var u)&&u.Scheme is "ws" or "wss"&&u.IdnHost is "127.0.0.1" or "[::1]" or "::1"&&u.Port>0&&u.UserInfo.Length==0&&u.Query.Length==0&&u.Fragment.Length==0;
    internal static bool AccountId(string? id)=>id is {Length:>=1 and <=20}&&id.All(char.IsAsciiDigit)&&id!="0";
    private static string Id(JsonElement obj,string name)=>obj.TryGetProperty(name,out var v)&&v.ValueKind is JsonValueKind.Number or JsonValueKind.String ? v.ToString() : "";

    private async Task RunAsync()
    {
        using var http=new HttpMessageInvoker(new SocketsHttpHandler{UseProxy=false,UseCookies=false,AllowAutoRedirect=false,ConnectTimeout=TimeSpan.FromSeconds(3)});
        while(!stop.IsCancellationRequested){
            var cfg=settings();
            if(!cfg.QqEnabled){status="已关闭";await Task.Delay(600,stop.Token);continue;}
            using var ws=new ClientWebSocket();using var lifetime=CancellationTokenSource.CreateLinkedTokenSource(stop.Token);current=lifetime;
            var ct=lifetime.Token;
            var inbox=Channel.CreateBounded<Incoming>(new BoundedChannelOptions(128){SingleReader=true,SingleWriter=true});
            Task? consumer=null;
            try{
                status="正在连接";var key=Environment.GetEnvironmentVariable("Q_PET_ONEBOT_TOKEN");
                if(!string.IsNullOrWhiteSpace(key))ws.Options.SetRequestHeader("Authorization","Bearer "+key);
                using(var handshake=CancellationTokenSource.CreateLinkedTokenSource(ct)){handshake.CancelAfter(5000);await ws.ConnectAsync(new Uri(cfg.Gateway),http,handshake.Token);}
                socket=ws;status="OneBot 已连接";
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
                    try{using var doc=JsonDocument.Parse(buffer.AsMemory(0,offset));input=Decode(doc.RootElement,cfg);}
                    catch(JsonException){continue;}
                    if(input is not null)await inbox.Writer.WriteAsync(input,ct);
                    if(consumer.IsFaulted)await consumer;
                }
            }catch(Exception e) when(e is WebSocketException or HttpRequestException or IOException or InvalidDataException or OperationCanceledException or InvalidOperationException){status="网关离线，等待重连";}
            finally{socket=null;current=null;lifetime.Cancel();inbox.Writer.TryComplete();if(consumer is not null){try{await consumer;}catch(OperationCanceledException){}catch(WebSocketException){}catch(IOException){}}
                foreach(var p in pending)if(pending.TryRemove(p.Key,out var wait))wait.Ack.TrySetResult(false);}
            if(!stop.IsCancellationRequested)await Task.Delay(1500,stop.Token);
        }
    }

    private Incoming? Decode(JsonElement e,SocialSettings cfg)
    {
        if(e.ValueKind!=JsonValueKind.Object)return null;
        string echo=Id(e,"echo");
        if(echo.Length>0&&pending.TryRemove(echo,out var request)){
            bool ok=Id(e,"status")=="ok"&&Id(e,"retcode")=="0";
            if(ok&&e.TryGetProperty("data",out var data)&&data.ValueKind==JsonValueKind.Object){var sent=Id(data,"message_id");if(sent.Length>0)acknowledge(request.Scope,sent,request.Text);}
            request.Ack.TrySetResult(ok);return null;
        }
        if(Id(e,"post_type")!="message")return null;
        var kind=Id(e,"message_type");string who=Id(e,"user_id"),self=Id(e,"self_id"),id=Id(e,"message_id"),group=Id(e,"group_id");
        if(who==self||!AccountId(who)||id.Length is 0 or >80||kind is not ("group" or "private"))return null;
        bool direct=kind=="private";
        if(direct?who!=cfg.OwnerQq:!cfg.Groups.Contains(group,StringComparer.Ordinal))return null;
        string scope=direct?"owner":"qq-group:"+group;
        if(!e.TryGetProperty("message",out var m))return null;
        var text=new System.Text.StringBuilder();bool addressed=false;string? quote=null;
        if(m.ValueKind==JsonValueKind.Array){foreach(var seg in m.EnumerateArray()){
            if(seg.ValueKind!=JsonValueKind.Object||!seg.TryGetProperty("data",out var data)||data.ValueKind!=JsonValueKind.Object)continue;
            switch(Id(seg,"type")) {case "at":addressed|=Id(data,"qq")==self;break;case "reply":quote=Id(data,"id");break;case "text":text.Append(Id(data,"text"));break;}
        }}else if(m.ValueKind==JsonValueKind.String){var raw=m.GetString()!;addressed=self.Length>0&&raw.Contains("[CQ:at,qq="+self+"]",StringComparison.Ordinal);var match=Regex.Match(raw,@"\[CQ:reply,id=(-?\d+)\]");if(match.Success)quote=match.Groups[1].Value;text.Append(Regex.Replace(raw,@"\[CQ:[^\]]{1,512}\]",""));}
        bool mine=quote is {Length:>0}&&wasSelf(scope,quote);
        var at=DateTimeOffset.UtcNow;
        if(long.TryParse(Id(e,"time"),out var unix)&&unix is >0 and <253402300800)at=DateTimeOffset.FromUnixTimeSeconds(unix);
        return new(scope,id,who,text.ToString(),direct,addressed,mine,quote is {Length:>0}&&!mine,quote,at);
    }

    private async Task ConsumeAsync(ChannelReader<Incoming> reader,CancellationToken ct)
    {
        await foreach(var m in reader.ReadAllAsync(ct)){
            try {
                var plan=await decide(m,ct);
                foreach(var line in plan.Lines){if(!await SendLineAsync(m.Scope,line,ct))break;if(plan.Lines.Count>1)await Task.Delay(220,ct);}
            }catch(Exception e)when(e is IOException or InvalidDataException or JsonException){status="本机社交数据需要检查";}
        }
    }

    internal async Task<bool> SendLineAsync(string scope,SocialLine line,CancellationToken ct)
    {
        var cfg=settings();var ws=socket;
        bool dm=scope=="owner";var target=dm?cfg.OwnerQq:scope.StartsWith("qq-group:",StringComparison.Ordinal)?scope[9..]:"";
        if(!cfg.QqEnabled||ws?.State!=WebSocketState.Open||!AccountId(target)||(!dm&&!cfg.Groups.Contains(target,StringComparer.Ordinal)))return false;
        var segments=new List<object>();
        if(line.ReplyTo is {Length:>0 and <=20} id&&long.TryParse(id,out _))segments.Add(new{type="reply",data=new{id}});
        segments.Add(new{type="text",data=new{text=line.Text}});
        var args=new Dictionary<string,object>{{dm?"user_id":"group_id",target},{"message",segments}};
        var echo=Guid.NewGuid().ToString("N");var ack=new TaskCompletionSource<bool>(TaskCreationOptions.RunContinuationsAsynchronously);
        pending[echo]=(scope,line.Text,ack);
        try{
            var pkt=JsonSerializer.SerializeToUtf8Bytes(new{action=dm?"send_private_msg":"send_group_msg",@params=args,echo});
            await send.WaitAsync(ct);try{await ws.SendAsync(pkt.AsMemory(),WebSocketMessageType.Text,true,ct);}finally{send.Release();}
            try{return await ack.Task.WaitAsync(TimeSpan.FromSeconds(6),ct);}catch(TimeoutException){status="发送未获确认";return false;}
        }catch(WebSocketException){return false;}finally{pending.TryRemove(echo,out _);}
    }
    public async ValueTask DisposeAsync(){stop.Cancel();Reconnect();try{await runner;}catch(OperationCanceledException){}stop.Dispose();send.Dispose();}
}
