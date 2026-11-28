using System.Net.Http.Headers;
using System.Text.Json;

namespace QPet.Social;

internal sealed partial class LocalModel
{
    private sealed record DirectoryCache(string BaseUrl,string Api,CredentialRef Binding,string[] Models);
    private readonly string directoryFile=Path.Combine(root,"model-directory.json");
    private readonly object directoryLock=new();

    private static string ApiRoot(Provider p)
    {
        var address=p.BaseUrl.TrimEnd('/');
        return address.EndsWith("/v1",StringComparison.Ordinal)?address:address+"/v1";
    }

    internal static bool UsableId(string? id)=>id is {Length:>0 and <=200} && char.IsAsciiLetterOrDigit(id[0]) &&
        id.All(c=>char.IsAsciiLetterOrDigit(c)||"-_.:/@+~[]".Contains(c)) && CompanionMemory.Sanitize(id)==id;

    private ModelCatalog CatalogFor(Provider p)
    {
        string[] discovered=[];
        lock(directoryLock)
        {
            if(File.Exists(directoryFile))
            {
                try
                {
                    var cache=JsonSerializer.Deserialize<DirectoryCache>(File.ReadAllBytes(directoryFile),Json);
                    if(cache is not null && cache.BaseUrl==ApiRoot(p) && cache.Api==p.Api && cache.Binding==p.CredentialRef &&
                        cache.Models is {Length:>0 and <=2000} && cache.Models.All(UsableId))
                        discovered=cache.Models;
                }
                catch(JsonException) { /* An interrupted or obsolete cache can be fetched again. */ }
            }
        }
        var ids=p.Models.Select(m=>m.Id).Concat(discovered).Distinct(StringComparer.Ordinal).ToArray();
        return new(true,ids,p.Api,p.DefaultModel);
    }

    private async Task<HttpResponseMessage> GetDirectoryPageAsync(string url,string credential,bool anthropicAuth,CancellationToken ct)
    {
        using var request=new HttpRequestMessage(HttpMethod.Get,url);
        if(anthropicAuth)
        {
            request.Headers.Add("x-api-key",credential);
            request.Headers.Add("anthropic-version","2023-06-01");
        }
        else request.Headers.Authorization=new AuthenticationHeaderValue("Bearer",credential);
        return await client.SendAsync(request,HttpCompletionOption.ResponseHeadersRead,ct);
    }

    internal async Task<(int Count,ModelCatalog Catalog)> RefreshDirectoryAsync(CancellationToken ct)
    {
        var provider=Read()??throw new InvalidDataException("请先绑定本机模型服务。");
        var credential=Credential(provider);
        if(string.IsNullOrWhiteSpace(credential))throw new InvalidDataException("本机模型凭据不可用，请检查绑定。");
        using var budget=CancellationTokenSource.CreateLinkedTokenSource(ct);
        budget.CancelAfter(TimeSpan.FromSeconds(12));
        var endpoint=ApiRoot(provider)+"/models";
        var ids=new HashSet<string>(StringComparer.Ordinal);
        var cursors=new HashSet<string>(StringComparer.Ordinal);
        string? cursor=null;
        bool anthropicAuth=false;
        do
        {
            var url=cursor is null?endpoint:endpoint+"?after_id="+Uri.EscapeDataString(cursor);
            // An aggregate proxy can route x-api-key and Bearer to different catalogs.
            // Query the OpenAI-compatible directory first, using one authentication scheme per request.
            var pageResponse=await GetDirectoryPageAsync(url,credential,anthropicAuth,budget.Token);
            if(cursor is null && pageResponse.StatusCode is System.Net.HttpStatusCode.Unauthorized or System.Net.HttpStatusCode.Forbidden)
            {
                pageResponse.Dispose();
                anthropicAuth=true;
                pageResponse=await GetDirectoryPageAsync(url,credential,anthropicAuth,budget.Token);
            }
            using var response=pageResponse;
            if(!response.IsSuccessStatusCode)throw new InvalidDataException($"本机代理返回 HTTP {(int)response.StatusCode}。");
            using var stream=await response.Content.ReadAsStreamAsync(budget.Token);
            var buffer=new byte[1024*1024+1];
            var size=await stream.ReadAtLeastAsync(buffer,buffer.Length,false,budget.Token);
            if(size==buffer.Length)throw new InvalidDataException("模型目录过大。");
            using var doc=JsonDocument.Parse(buffer.AsMemory(0,size));
            var page=doc.RootElement;
            if(page.ValueKind!=JsonValueKind.Object || !page.TryGetProperty("data",out var data) || data.ValueKind!=JsonValueKind.Array)
                throw new InvalidDataException("本机代理未返回有效模型目录。");
            foreach(var item in data.EnumerateArray())
            {
                if(item.ValueKind==JsonValueKind.Object && item.TryGetProperty("id",out var value) && value.ValueKind==JsonValueKind.String &&
                    value.GetString() is { } id && UsableId(id) && !id.Contains(credential,StringComparison.Ordinal))
                    ids.Add(id);
                if(ids.Count>2000)throw new InvalidDataException("模型目录过大。");
            }
            cursor=null;
            if(page.TryGetProperty("has_more",out var more) && more.ValueKind==JsonValueKind.True)
            {
                if(!page.TryGetProperty("last_id",out var last) || last.ValueKind!=JsonValueKind.String ||
                    !UsableId(cursor=last.GetString()) || !cursors.Add(cursor!) || cursors.Count>=32)
                    throw new InvalidDataException("模型目录分页不完整。");
            }
        }while(cursor is not null);
        if(ids.Count==0)throw new InvalidDataException("本机代理没有返回可选的模型。");
        var sorted=ids.Order(StringComparer.Ordinal).ToArray();
        var cache=new DirectoryCache(ApiRoot(provider),provider.Api,provider.CredentialRef,sorted);
        lock(directoryLock)
        {
            var current=Read();
            if(current is null || ApiRoot(current)!=cache.BaseUrl || current.CredentialRef!=cache.Binding)
                throw new InvalidDataException("本机模型绑定已变更，请重新获取。");
            var tmp=directoryFile+"."+Guid.NewGuid().ToString("N")+".tmp";
            try
            {
                File.WriteAllBytes(tmp,JsonSerializer.SerializeToUtf8Bytes(cache,Json));
                File.Move(tmp,directoryFile,true);
            }
            finally{File.Delete(tmp);}
            return(sorted.Length,CatalogFor(current));
        }
    }
}
