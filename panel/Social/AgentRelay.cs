using System.Net;
using System.Security.Cryptography;
using System.Text.Json;
using Microsoft.AspNetCore.Hosting.Server;
using Microsoft.AspNetCore.Hosting.Server.Features;

namespace QPet.Social;

// A one-turn local model endpoint. The external agent receives only a temporary loopback credential.
// Responses clients and Messages clients share the user's selected model and provider protocol.
internal sealed class AgentRelay : IAsyncDisposable
{
    private readonly WebApplication app;
    private readonly string model;
    private readonly string input;
    private readonly Func<string,CancellationToken,Task<ProviderReply>> generate;
    private readonly CancellationTokenSource lifetime;
    private readonly object gate=new();
    private Task<ProviderReply?>? generation;
    private volatile string stage="尚未收到 Agent 模型请求";
    internal string Stage=>stage;
    internal bool Answered {get;private set;}
    internal string Ticket {get;}=Convert.ToHexString(RandomNumberGenerator.GetBytes(24));
    internal string Url {get;private set;}="";

    private AgentRelay(string model,string input,Func<string,CancellationToken,Task<ProviderReply>> generate,CancellationToken lifetime)
    {
        this.model=model;this.input=input;this.generate=generate;
        this.lifetime=CancellationTokenSource.CreateLinkedTokenSource(lifetime);
        var builder=WebApplication.CreateSlimBuilder(new WebApplicationOptions{Args=[]});
        builder.Logging.ClearProviders();
        builder.WebHost.ConfigureKestrel(o=>{o.AddServerHeader=false;o.Limits.MaxRequestBodySize=512*1024;o.Listen(IPAddress.Loopback,0);});
        app=builder.Build();
    }

    internal static async Task<AgentRelay> OpenAsync(string backend,string model,string input,Func<string,CancellationToken,Task<ProviderReply>> generate,CancellationToken ct)
    {
        var relay=new AgentRelay(model,input,generate,ct);
        bool pi=backend=="pi";
        relay.app.MapPost(pi?"/v1/messages":"/v1/responses",(HttpContext c)=>relay.HandleAsync(c,pi));
        try
        {
            await relay.app.StartAsync(ct);
            relay.Url=relay.app.Services.GetRequiredService<IServer>().Features.Get<IServerAddressesFeature>()!.Addresses.Single().TrimEnd('/');
            return relay;
        }
        catch{await relay.DisposeAsync();throw;}
    }

    private static IEnumerable<string> UserText(JsonElement request,string name)
    {
        if(!request.TryGetProperty(name,out var turns))yield break;
        if(turns.ValueKind==JsonValueKind.String){yield return turns.GetString()!;yield break;}
        if(turns.ValueKind!=JsonValueKind.Array)yield break;
        foreach(var t in turns.EnumerateArray())
        {
            if(t.ValueKind!=JsonValueKind.Object||!t.TryGetProperty("role",out var role)||role.ValueKind!=JsonValueKind.String||role.GetString()!="user"||
                !t.TryGetProperty("content",out var content))continue;
            if(content.ValueKind==JsonValueKind.String){yield return content.GetString()!;continue;}
            if(content.ValueKind!=JsonValueKind.Array)continue;
            foreach(var block in content.EnumerateArray())
                if(block.ValueKind==JsonValueKind.Object&&block.TryGetProperty("text",out var text)&&text.ValueKind==JsonValueKind.String)
                    yield return text.GetString()!;
        }
    }

    private void Rejected(string reason)
    {
        // Unrelated or malformed requests must not replace a real inference result or failure.
        lock(gate)if(generation is null)stage=reason;
    }

    private async Task<ProviderReply?> GenerateOnceAsync()
    {
        try
        {
            // A disconnected HTTP attempt may be retried by the agent. Only the turn owns inference cancellation.
            var reply=await generate(input,lifetime.Token);
            if(string.IsNullOrWhiteSpace(reply.Text)){stage="本机代理返回空回复";return null;}
            stage="本机代理已返回回复";
            return reply;
        }
        catch(HttpRequestException e)
        {stage=ProviderFailureException.HttpMessage(e.StatusCode);}
        catch(OperationCanceledException){stage="本机代理请求已取消或超时";}
        catch(Exception e)when(e is InvalidDataException or JsonException or InvalidOperationException or KeyNotFoundException or FormatException)
        {stage="本机代理返回无效响应";}
        catch(ProviderFailureException e){stage=e.Message;}
        catch(IOException){stage="本机代理连接中断";}
        return null;
    }

    private async Task HandleAsync(HttpContext c,bool pi)
    {
        var req=c.Request;
        if(req.Host.Value!=$"127.0.0.1:{c.Connection.LocalPort}"||req.Headers.ContainsKey("Origin")||
            (req.Headers["x-api-key"]!=Ticket&&req.Headers.Authorization!="Bearer "+Ticket))
        {Rejected("Agent 鉴权或来源校验未通过");c.Response.StatusCode=403;return;}
        using var stop=CancellationTokenSource.CreateLinkedTokenSource(lifetime.Token,c.RequestAborted);
        var ct=stop.Token;
        try
        {
            using var doc=await JsonDocument.ParseAsync(req.Body,cancellationToken:ct);
            var body=doc.RootElement;
            if(body.ValueKind!=JsonValueKind.Object)
            {Rejected("Agent 请求格式无效");c.Response.StatusCode=400;return;}
            if(!body.TryGetProperty("model",out var m)||m.ValueKind!=JsonValueKind.String||m.GetString()!=model)
            {Rejected("Agent 请求模型与本轮所选模型不符");c.Response.StatusCode=400;return;}
            if(!UserText(body,pi?"messages":"input").Any(text=>text.Trim()==input))
            {Rejected("Agent 输入与本轮聊天范围不符");c.Response.StatusCode=400;return;}
            Task<ProviderReply?> pending;
            lock(gate)
            {
                if(generation is null){stage="本机代理尚未完成回复";generation=GenerateOnceAsync();}
                pending=generation;
            }
            // Only the exact scoped input is forwarded; a provider can return text, never an executable tool item.
            // Valid retries share this same result, including failures, and never spend another model request.
            var reply=await pending.WaitAsync(ct);
            if(reply is null){c.Response.StatusCode=502;return;}
            bool streaming=body.TryGetProperty("stream",out var stream)&&stream.ValueKind==JsonValueKind.True;
            if(pi)await MessagesAsync(c.Response,reply,streaming,ct);
            else await ResponsesAsync(c.Response,reply,streaming,ct);
            Answered=true;stage="本机代理已回复";
        }
        catch(JsonException)
        {Rejected("Agent 请求 JSON 格式无效");if(!c.Response.HasStarted)c.Response.StatusCode=400;}
        catch(Exception e) when(e is IOException or HttpRequestException or InvalidOperationException or OperationCanceledException)
        {if(!c.Response.HasStarted)c.Response.StatusCode=502;}
    }

    private static async Task Event(HttpResponse response,string name,object value,CancellationToken ct)
    {
        await response.WriteAsync($"event: {name}\ndata: {JsonSerializer.Serialize(value)}\n\n",ct);
    }
    private async Task MessagesAsync(HttpResponse response,ProviderReply reply,bool stream,CancellationToken ct)
    {
        var id="msg_"+Guid.NewGuid().ToString("N");
        var text=reply.Text;
        var usage=new{input_tokens=reply.Input,output_tokens=reply.Output,cache_read_input_tokens=reply.Cached,cache_creation_input_tokens=reply.CacheWrite};
        if(!stream){await response.WriteAsJsonAsync(new{id,type="message",role="assistant",model,content=new[]{new{type="text",text}},stop_reason="end_turn",usage},ct);return;}
        response.ContentType="text/event-stream";
        await Event(response,"message_start",new{type="message_start",message=new{id,type="message",role="assistant",model,content=Array.Empty<object>(),stop_reason=(string?)null,usage}},ct);
        await Event(response,"content_block_start",new{type="content_block_start",index=0,content_block=new{type="text",text=""}},ct);
        await Event(response,"content_block_delta",new{type="content_block_delta",index=0,delta=new{type="text_delta",text}},ct);
        await Event(response,"content_block_stop",new{type="content_block_stop",index=0},ct);
        await Event(response,"message_delta",new{type="message_delta",delta=new{stop_reason="end_turn",stop_sequence=(string?)null},usage},ct);
        await Event(response,"message_stop",new{type="message_stop"},ct);
    }
    private async Task ResponsesAsync(HttpResponse response,ProviderReply reply,bool stream,CancellationToken ct)
    {
        var id="resp_"+Guid.NewGuid().ToString("N");var message="msg_"+Guid.NewGuid().ToString("N");
        var now=DateTimeOffset.UtcNow.ToUnixTimeSeconds();
        var text=reply.Text;
        var part=new{type="output_text",text,annotations=Array.Empty<object>()};
        var item=new{id=message,type="message",role="assistant",status="completed",content=new[]{part}};
        var completed=new{id,@object="response",created_at=now,status="completed",model,output=new[]{item},
            usage=reply.Input is {} n && reply.Output is {} o ? new{input_tokens=n+reply.Cached+reply.CacheWrite,output_tokens=o,
                total_tokens=n+reply.Cached+reply.CacheWrite+o,input_tokens_details=new{cached_tokens=reply.Cached}} : null};
        if(!stream){await response.WriteAsJsonAsync(completed,ct);return;}
        response.ContentType="text/event-stream";
        await Event(response,"response.created",new{type="response.created",sequence_number=0,response=new{id,@object="response",created_at=now,status="in_progress",model,output=Array.Empty<object>()}},ct);
        await Event(response,"response.output_item.added",new{type="response.output_item.added",sequence_number=1,output_index=0,item=new{id=message,type="message",role="assistant",status="in_progress",content=Array.Empty<object>()}},ct);
        await Event(response,"response.content_part.added",new{type="response.content_part.added",sequence_number=2,item_id=message,output_index=0,content_index=0,part=new{type="output_text",text="",annotations=Array.Empty<object>()}},ct);
        await Event(response,"response.output_text.delta",new{type="response.output_text.delta",sequence_number=3,item_id=message,output_index=0,content_index=0,delta=text},ct);
        await Event(response,"response.output_text.done",new{type="response.output_text.done",sequence_number=4,item_id=message,output_index=0,content_index=0,text},ct);
        await Event(response,"response.output_item.done",new{type="response.output_item.done",sequence_number=5,output_index=0,item},ct);
        await Event(response,"response.completed",new{type="response.completed",sequence_number=6,response=completed},ct);
    }
    public async ValueTask DisposeAsync()
    {
        try{await lifetime.CancelAsync();await app.StopAsync();await app.DisposeAsync();}
        finally{lifetime.Dispose();}
    }
}
