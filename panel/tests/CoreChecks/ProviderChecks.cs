using System.Net;
using System.Text.Json;
using QPet.Social;

internal static class ProviderChecks
{
    private const string Final = """{"lines":[{"text":"7"}],"endRound":true}""";
    private const string PrivateBody = "provider-private-fixture-body-do-not-display";

    private static ProviderReply Parse(string api,object body)=>
        ProviderResponse.Parse(api,JsonSerializer.SerializeToElement(body));

    private static object Anthropic(string reason="end_turn",object[]? content=null)=>new
    {
        id="msg_fixture",type="message",role="assistant",model="fixture",stop_reason=reason,
        content=content??new object[]{new{type="text",text=Final}},
        usage=new{input_tokens=11,output_tokens=7,cache_read_input_tokens=3,cache_creation_input_tokens=2}
    };

    private static object ResponseMessage(object[]? content=null,string status="completed")=>new
    {
        id="msg_fixture",type="message",role="assistant",status,
        content=content??new object[]{new{type="output_text",text=Final,annotations=Array.Empty<object>()}}
    };

    private static object Responses(string status="completed",object[]? output=null,object? incomplete=null)=>new
    {
        id="resp_fixture",@object="response",status,model="fixture",error=(object?)null,
        incomplete_details=incomplete,output=output??new[]{ResponseMessage()},
        usage=new{input_tokens=20,output_tokens=9,input_tokens_details=new{cached_tokens=3}}
    };

    private static object Chat(object? content,string reason="stop",object? tools=null,object? function=null,string? refusal=null)=>new
    {
        id="chatcmpl_fixture",@object="chat.completion",model="fixture",
        choices=new[]{new{index=0,finish_reason=reason,message=new
        {
            role="assistant",content,reasoning_content=PrivateBody,tool_calls=tools,function_call=function,refusal
        }}},
        usage=new{prompt_tokens=20,completion_tokens=9,prompt_tokens_details=new{cached_tokens=3}}
    };

    internal static void Run(Action<bool,string> check)
    {
        void Reject(string api,object body,string label,string? expected=null)
        {
            ProviderFailureException? failure=null;
            try{Parse(api,body);}
            catch(ProviderFailureException error){failure=error;}
            check(failure is not null && (expected is null||failure.Message==expected) &&
                !failure.Message.Contains(PrivateBody,StringComparison.Ordinal) &&
                !failure.Message.Contains(Final,StringComparison.Ordinal),label);
        }

        var defaults=new SocialSettings();
        check(defaults.ModelOutputTokens==4096&&LocalModel.OutputBudget(defaults.ModelOutputTokens)==4096,
            "model generation defaults to a 4096-token budget");
        var settings=new SocialSettings{ModelOutputTokens=8192};
        var restored=JsonSerializer.Deserialize<SocialSettings>(JsonSerializer.Serialize(settings))!;
        check(restored.ModelOutputTokens==8192&&LocalModel.OutputBudget(restored.ModelOutputTokens)==8192,
            "a configured 8192-token budget survives settings serialization");
        check(LocalModel.OutputBudget(4096,1024)==1024&&LocalModel.OutputBudget(8192,1024)==1024,
            "a model declaring maxTokens 1024 limits either configured budget");
        check(LocalModel.OutputBudget(8192,16384)==8192&&LocalModel.OutputBudget(8192,0)==8192&&
            LocalModel.OutputBudget(100000)==32768&&LocalModel.OutputBudget(1)==256,
            "budget bounds and absent model ceilings do not silently reduce a valid configuration");

        var anthropic=Parse("anthropic-messages",Anthropic(content:new object[]{
            new{type="thinking",thinking=PrivateBody},new{type="redacted_thinking",data=PrivateBody},
            new{type="text",text=Final}
        }));
        check(anthropic.Text==Final&&!anthropic.Text.Contains(PrivateBody,StringComparison.Ordinal),
            "Anthropic final text excludes thinking and redacted-thinking blocks");

        var responses=Parse("openai-responses",Responses(output:new object[]{
            new{type="reasoning",summary=new[]{new{type="summary_text",text=PrivateBody}}},
            ResponseMessage(new object[]{new{type="output_text",text=Final[..15]},new{type="output_text",text=Final[15..]}})
        }));
        check(responses.Text==Final&&!responses.Text.Contains(PrivateBody,StringComparison.Ordinal),
            "Responses joins final message blocks and excludes reasoning summaries");

        var chat=Parse("openai-completions",Chat(Final));
        check(chat.Text==Final&&!chat.Text.Contains(PrivateBody,StringComparison.Ordinal),
            "Chat Completions reads content without exposing reasoning_content");
        check(anthropic.Input==11&&anthropic.Cached==3&&anthropic.CacheWrite==2&&
            responses.Input==17&&responses.Cached==3&&chat.Input==17&&chat.Cached==3,
            "cached tokens remain separate so relay totals do not count OpenAI cache hits twice");

        // Each truncated fixture contains syntactically complete JSON. A parser
        // must still honor the provider's explicit unfinished-generation state.
        Reject("anthropic-messages",Anthropic("max_tokens"),
            "Anthropic max_tokens rejects even a complete-looking JSON answer",ProviderResponse.OutputLimit);
        Reject("openai-completions",Chat(Final,"length"),
            "Chat Completions length rejects even a complete-looking JSON answer",ProviderResponse.OutputLimit);
        Reject("openai-responses",Responses("incomplete",incomplete:new{reason="max_output_tokens"}),
            "Responses max_output_tokens rejects even a complete-looking JSON answer",ProviderResponse.OutputLimit);
        Reject("openai-responses",Responses("incomplete",incomplete:new{reason="content_filter"}),
            "an incomplete Responses result cannot be treated as a completed reply");
        Reject("openai-responses",Responses("in_progress"),
            "an in-progress Responses result cannot be treated as a completed reply");
        Reject("openai-responses",Responses(output:new[]{ResponseMessage(status:"incomplete")}),
            "an incomplete message is rejected even when its response claims completion");

        Reject("anthropic-messages",Anthropic(content:new object[]{new{type="thinking",thinking=PrivateBody}}),
            "Anthropic thinking-only output has no final reply",ProviderResponse.NoFinalText);
        Reject("openai-responses",Responses(output:new object[]{
            new{type="reasoning",summary=new[]{new{type="summary_text",text=PrivateBody}}}
        }),"Responses reasoning-only output has no final reply",ProviderResponse.NoFinalText);
        Reject("openai-completions",Chat(null),
            "Chat Completions reasoning-only output has no final reply",ProviderResponse.NoFinalText);

        foreach(var kind in new[]{"tool_use","server_tool_use"})
            Reject("anthropic-messages",Anthropic(content:new object[]{
                new{type=kind,id="tool_fixture",name="fixture",input=new{value=PrivateBody}},new{type="text",text=Final}
            }),"Anthropic "+kind+" cannot be hidden beside final text");
        foreach(var kind in new[]{"function_call","custom_tool_call","web_search_call","mcp_call","mcp_approval_request"})
            Reject("openai-responses",Responses(output:new object[]{
                new{type=kind,id="call_fixture",status="completed",arguments=PrivateBody},ResponseMessage()
            }),"Responses "+kind+" cannot be hidden beside final text");
        Reject("openai-completions",Chat(Final,tools:new[]{new{id="call_fixture",type="function",function=new{name="fixture",arguments=PrivateBody}}}),
            "Chat Completions tool_calls cannot be hidden beside final text");
        Reject("openai-completions",Chat(Final,function:new{name="fixture",arguments=PrivateBody}),
            "legacy Chat Completions function_call cannot be hidden beside final text");

        Reject("openai-responses",Responses("failed"),"failed Responses output is never accepted as final text");
        Reject("anthropic-messages",Anthropic("refusal"),"Anthropic refusal is not a successful final reply");
        Reject("anthropic-messages",Anthropic("pause_turn"),"Anthropic pause_turn is not a successful final reply");
        Reject("openai-responses",Responses(output:new[]{ResponseMessage(new object[]{
            new{type="refusal",refusal=PrivateBody},new{type="output_text",text=Final}
        })}),"Responses refusal does not leak its provider text or accept an adjacent final block");
        Reject("openai-completions",Chat(Final,refusal:PrivateBody),
            "Chat Completions refusal does not leak its provider text or accept adjacent content");
        Reject("openai-completions",Chat(Final,"content_filter"),
            "Chat Completions content_filter is not a successful final reply");

        foreach(var api in new[]{"anthropic-messages","openai-responses","openai-completions"})
            Reject(api,new{error=new{message=PrivateBody,code=PrivateBody},text=Final},
                api+" errors expose only a fixed diagnostic, never provider-echoed content");
        Reject("openai-responses",Array.Empty<object>(),"non-object provider responses produce a controlled format error");
        check(ProviderFailureException.HttpMessage(HttpStatusCode.Unauthorized).Contains("401",StringComparison.Ordinal)&&
            ProviderFailureException.HttpMessage(HttpStatusCode.TooManyRequests).Contains("429",StringComparison.Ordinal)&&
            ProviderFailureException.HttpMessage(null)=="本机代理连接失败",
            "transport diagnostics retain HTTP status without copying provider bodies");
    }
}
