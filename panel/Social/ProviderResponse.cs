using System.Net;
using System.Text.Json;

namespace QPet.Social;

// Messages originate here, never from provider response bodies or arbitrary exception text.
internal sealed class ProviderFailureException(string message):IOException(message)
{
    internal static string HttpMessage(HttpStatusCode? code)=>code switch
    {
        HttpStatusCode.Unauthorized or HttpStatusCode.Forbidden=>$"本机代理鉴权失败（HTTP {(int)code.Value}）",
        HttpStatusCode.NotFound=>"本机代理未找到所选模型或接口（HTTP 404）",
        HttpStatusCode.BadRequest or HttpStatusCode.UnprocessableEntity=>$"本机代理拒绝请求（HTTP {(int)code.Value}，请核对模型与接口参数）",
        HttpStatusCode.TooManyRequests=>"本机代理限制请求（HTTP 429，请检查限流与额度）",
        {} status=>$"本机代理请求失败（HTTP {(int)status}）",
        _=>"本机代理连接失败"
    };
}

internal static class ProviderResponse
{
    internal const string OutputLimit="模型达到生成预算上限，未完成最终回复；可在模型设置中提高生成预算";
    internal const string NoFinalText="模型未返回最终文字（思考内容不能作为回复）";
    private static ProviderFailureException Invalid()=>new("本机代理返回的消息格式无效");
    private static JsonElement Field(JsonElement value,string name)=>value.ValueKind==JsonValueKind.Object&&value.TryGetProperty(name,out var field)?field:default;
    private static string? Text(JsonElement value)=>value.ValueKind==JsonValueKind.String?value.GetString():null;
    private static string? Text(JsonElement value,string name)=>Text(Field(value,name));
    private static long? Count(JsonElement value,string name)
    {
        var field=Field(value,name);
        return field.ValueKind==JsonValueKind.Number&&field.TryGetInt64(out var count)&&count>=0?count:null;
    }
    private static string Blocks(JsonElement blocks,string type)
    {
        if(blocks.ValueKind!=JsonValueKind.Array)throw Invalid();
        return string.Concat(blocks.EnumerateArray().Where(b=>Text(b,"type")==type).Select(b=>Text(b,"text")));
    }
    private static bool HasType(JsonElement blocks,string type)=>blocks.ValueKind==JsonValueKind.Array&&blocks.EnumerateArray().Any(b=>Text(b,"type")==type);
    private static void RejectAction(bool requested)
    {
        if(requested)throw new ProviderFailureException("模型请求调用工具，本轮未获得最终回复");
    }

    internal static ProviderReply Parse(string api,JsonElement doc)
    {
        if(doc.ValueKind!=JsonValueKind.Object)throw Invalid();
        if(Field(doc,"error").ValueKind is not (JsonValueKind.Undefined or JsonValueKind.Null))
            throw new ProviderFailureException("本机代理报告模型生成失败");
        var usage=Field(doc,"usage");
        string value;
        long? input,output;
        long cached=0,cacheWrite=0;
        if(api=="anthropic-messages")
        {
            var reason=Text(doc,"stop_reason");
            if(reason=="max_tokens")throw new ProviderFailureException(OutputLimit);
            if(reason=="refusal")throw new ProviderFailureException("模型未接受本轮请求");
            if(reason=="pause_turn")throw new ProviderFailureException("模型暂停生成，未完成最终回复");
            var content=Field(doc,"content");
            RejectAction(reason=="tool_use"||HasType(content,"tool_use")||HasType(content,"server_tool_use"));
            value=Blocks(content,"text");
            input=Count(usage,"input_tokens");output=Count(usage,"output_tokens");
            cached=Count(usage,"cache_read_input_tokens")??0;cacheWrite=Count(usage,"cache_creation_input_tokens")??0;
        }
        else if(api=="openai-responses")
        {
            var status=Text(doc,"status");
            if(status=="incomplete"&&Text(Field(doc,"incomplete_details"),"reason")=="max_output_tokens")
                throw new ProviderFailureException(OutputLimit);
            if(status=="failed")throw new ProviderFailureException("模型生成失败，未返回最终回复");
            if(status is not (null or "completed"))throw new ProviderFailureException("模型未完成最终回复");
            var items=Field(doc,"output");
            if(items.ValueKind!=JsonValueKind.Array)throw Invalid();
            var texts=new List<string>();
            foreach(var item in items.EnumerateArray())
            {
                var itemType=Text(item,"type");
                RejectAction(itemType is {} kind&&(kind.EndsWith("_call",StringComparison.Ordinal)||kind is "mcp_list_tools" or "mcp_approval_request"));
                if(Text(item,"type")!="message")continue;
                if(Text(item,"status") is {} messageStatus&&messageStatus!="completed")
                    throw new ProviderFailureException("模型未完成最终回复");
                var content=Field(item,"content");
                if(HasType(content,"refusal"))throw new ProviderFailureException("模型未接受本轮请求");
                texts.Add(Blocks(content,"output_text"));
            }
            value=string.Concat(texts);
            input=Count(usage,"input_tokens");output=Count(usage,"output_tokens");
            cached=Math.Min(Count(Field(usage,"input_tokens_details"),"cached_tokens")??0,input??long.MaxValue);
            if(input is {} total)input=total-cached;
        }
        else if(api=="openai-completions")
        {
            var choices=Field(doc,"choices");
            if(choices.ValueKind!=JsonValueKind.Array||choices.GetArrayLength()==0)throw Invalid();
            var choice=choices[0];var reason=Text(choice,"finish_reason");
            if(reason=="length")throw new ProviderFailureException(OutputLimit);
            if(reason=="content_filter")throw new ProviderFailureException("模型未接受本轮请求");
            var message=Field(choice,"message");var calls=Field(message,"tool_calls");
            RejectAction(reason is "tool_calls" or "function_call"||calls.ValueKind==JsonValueKind.Array&&calls.GetArrayLength()>0||Field(message,"function_call").ValueKind==JsonValueKind.Object);
            if(!string.IsNullOrEmpty(Text(message,"refusal")))throw new ProviderFailureException("模型未接受本轮请求");
            var content=Field(message,"content");
            value=Text(content)??(content.ValueKind==JsonValueKind.Array?Blocks(content,"text"):"");
            input=Count(usage,"prompt_tokens");output=Count(usage,"completion_tokens");
            cached=Math.Min(Count(Field(usage,"prompt_tokens_details"),"cached_tokens")??0,input??long.MaxValue);
            if(input is {} total)input=total-cached;
        }
        else throw Invalid();
        if(string.IsNullOrWhiteSpace(value))throw new ProviderFailureException(NoFinalText);
        return new(value,input,output,cached,cacheWrite);
    }
}
