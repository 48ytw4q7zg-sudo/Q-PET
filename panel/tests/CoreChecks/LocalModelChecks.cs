using System.Collections.Concurrent;
using System.Net;
using System.Text.Json;
using Microsoft.AspNetCore.Builder;
using Microsoft.AspNetCore.Hosting;
using Microsoft.AspNetCore.Hosting.Server;
using Microsoft.AspNetCore.Hosting.Server.Features;
using Microsoft.AspNetCore.Http;
using Microsoft.Extensions.DependencyInjection;
using Microsoft.Extensions.Logging;
using QPet.Social;

internal static class LocalModelChecks
{
    private const string KeyVariable="Q_PET_MODEL_KEY";
    private const string FixtureKey="qpet-loopback-fixture-only";
    private const string PrivateBody="private-provider-response-fixture-must-not-appear";
    private const string Final="""{"watch":true,"lines":[{"text":"七"}],"endRound":true,"gesture":"inspect"}""";
    private sealed record Request(string Path,JsonElement Body,bool Authenticated);

    internal static async Task RunAsync(string root,Action<bool,string> check)
    {
        // No provider discovery or user profile is involved: every configuration,
        // credential and HTTP endpoint belongs to this temporary test process.
        var directory=Directory.CreateDirectory(Path.Combine(root,"local-model-"+Guid.NewGuid().ToString("N"))).FullName;
        var requests=new ConcurrentQueue<Request>();
        var responseStatus=200;
        var builder=WebApplication.CreateSlimBuilder(new WebApplicationOptions{Args=[]});
        builder.Logging.ClearProviders();
        builder.WebHost.ConfigureKestrel(options=>{
            options.AddServerHeader=false;
            options.Limits.MaxRequestBodySize=64*1024;
            options.Listen(IPAddress.Loopback,0);
        });
        await using var server=builder.Build();
        async Task Respond(HttpContext context)
        {
            using var doc=await JsonDocument.ParseAsync(context.Request.Body,cancellationToken:context.RequestAborted);
            var body=doc.RootElement;
            var path=context.Request.Path.Value!;
            bool anthropic=path=="/v1/messages",responses=path=="/v1/responses";
            var authenticated=anthropic?context.Request.Headers["x-api-key"]==FixtureKey:
                context.Request.Headers.Authorization=="Bearer "+FixtureKey;
            requests.Enqueue(new(path,body.Clone(),authenticated));
            if(Volatile.Read(ref responseStatus)==503){
                context.Response.StatusCode=503;
                await context.Response.WriteAsJsonAsync(new{error=new{message=PrivateBody}},context.RequestAborted);
                return;
            }
            var model=body.GetProperty("model").GetString();
            object result=anthropic?new{
                id="msg_fixture",type="message",role="assistant",model,stop_reason="end_turn",stop_sequence=(string?)null,
                content=new[]{new{type="text",text=Final}},usage=new{input_tokens=12,output_tokens=9}
            }:responses?new{
                id="resp_fixture",@object="response",model,status="completed",error=(object?)null,incomplete_details=(object?)null,
                output=new[]{new{id="msg_fixture",type="message",role="assistant",status="completed",
                    content=new[]{new{type="output_text",text=Final,annotations=Array.Empty<object>()}}}},
                usage=new{input_tokens=12,output_tokens=9}
            }:new{
                id="chatcmpl_fixture",@object="chat.completion",model,
                choices=new[]{new{index=0,finish_reason="stop",message=new{role="assistant",content=Final}}},
                usage=new{prompt_tokens=12,completion_tokens=9}
            };
            await context.Response.WriteAsJsonAsync(result,context.RequestAborted);
        }
        foreach(var path in new[]{"/v1/messages","/v1/responses","/v1/chat/completions"})server.MapPost(path,Respond);
        var previousKey=Environment.GetEnvironmentVariable(KeyVariable,EnvironmentVariableTarget.Process);
        using var timeout=new CancellationTokenSource(TimeSpan.FromSeconds(20));
        try{
            Environment.SetEnvironmentVariable(KeyVariable,FixtureKey,EnvironmentVariableTarget.Process);
            await server.StartAsync(timeout.Token);
            var address=server.Services.GetRequiredService<IServer>().Features.Get<IServerAddressesFeature>()!.Addresses.Single();
            var memory=new MemorySnapshot([],[],null,[],null);
            foreach(var api in new[]{"anthropic-messages","openai-responses","openai-completions"}){
                var profile=Directory.CreateDirectory(Path.Combine(directory,api)).FullName;
                await File.WriteAllTextAsync(Path.Combine(profile,"model-provider.json"),JsonSerializer.Serialize(new{
                    baseUrl=address,api,credentialRef=new{source="env",id=KeyVariable},defaultModel="step-5-preview",
                    models=new object[]{new{id="step-5-preview"},new{id="hy4flash-free",maxTokens=1024}}
                }),timeout.Token);
                using var model=new LocalModel(profile);
                var plans=new List<(SocialPlan? Plan,string Status)>();
                foreach(var id in new[]{"step-5-preview","hy4flash-free"}){
                    bool direct=id=="step-5-preview";
                    var input=new Incoming(direct?"owner":"qq-group:fixture",api+"-"+id,"fixture-speaker",
                        "当前这轮："+api+" / "+id+"，请回答三加四 🐳",direct,true,false,false,null,DateTimeOffset.UtcNow);
                    plans.Add(await model.DecideAsync(input,memory,id,4096,timeout.Token,backend:"proxy"));
                    requests.TryDequeue(out var sent);
                    var content=sent is null?"{}":api=="openai-responses"?sent.Body.GetProperty("input").GetString()!:
                        sent.Body.GetProperty("messages").EnumerateArray().Single(m=>m.GetProperty("role").GetString()=="user").GetProperty("content").GetString()!;
                    using var envelope=JsonDocument.Parse(content);
                    var message=envelope.RootElement;
                    var path=api=="anthropic-messages"?"/v1/messages":api=="openai-responses"?"/v1/responses":"/v1/chat/completions";
                    check(sent is not null&&requests.IsEmpty&&sent.Path==path&&sent.Authenticated&&
                        sent.Body.GetProperty("model").GetString()==id&&
                        sent.Body.GetProperty(api=="openai-responses"?"max_output_tokens":"max_tokens").GetInt32()==(direct?4096:1024)&&
                        message.GetProperty("scope").GetString()==(direct?"私聊":"本群")&&
                        message.GetProperty("message").GetProperty("id").GetString()==input.Id&&
                        message.GetProperty("message").GetProperty("text").GetString()==input.Text,
                        api+" forwards "+id+" unchanged with the current message and "+(direct?"configured 4096-token budget":"declared 1024-token ceiling"));
                }
                check(plans.All(result=>result.Plan is {Route:"model",EndRound:true} plan&&
                    plan.Lines.Count==1&&plan.Lines[0].Text=="七"&&result.Status=="模型已回应"),
                    api+" converts both real loopback responses into usable plans");
            }
            Volatile.Write(ref responseStatus,503);
            using var failedModel=new LocalModel(Path.Combine(directory,"openai-responses"));
            var failed=await failedModel.DecideAsync(new("owner","failure-fixture","fixture-speaker","当前错误测试",true,true,false,false,null,DateTimeOffset.UtcNow),
                memory,"step-5-preview",4096,timeout.Token,backend:"proxy");
            check(requests.TryDequeue(out _)&&requests.IsEmpty&&failed.Plan is null&&
                failed.Status=="本机代理请求失败（HTTP 503），已使用本地回应"&&
                !failed.Status.Contains(PrivateBody,StringComparison.Ordinal)&&!failed.Status.Contains(FixtureKey,StringComparison.Ordinal),
                "real HTTP 503 produces a fixed fallback diagnosis without provider response text or credentials");
        }finally{
            Environment.SetEnvironmentVariable(KeyVariable,previousKey,EnvironmentVariableTarget.Process);
            await server.StopAsync();
        }
    }
}
