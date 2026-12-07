using System.Diagnostics;
using System.Text;
using System.Text.Json;
using System.Text.Json.Nodes;
using System.Text.Json.Serialization;
using QPet.Core;

namespace QPet.Social;

internal sealed partial class LocalModel
{
    internal sealed record SwitchRow(string App,string Id,string Name,string BaseUrl,string Api,string DefaultModel,
        JsonElement[] Models,bool Enabled,string Reason,string Fingerprint)
    {
        [JsonExtensionData] public Dictionary<string,JsonElement>? ExtensionData {get;init;}
    }
    private sealed record SwitchShelf(SwitchRow[] Entries,string? Selected)
    {
        public int SchemaVersion {get;init;}=PersonalDataSchema.Current;
        [JsonExtensionData] public Dictionary<string,JsonElement>? ExtensionData {get;init;}
    }
    private sealed record Auth(string Key, Dictionary<string,string>? Headers=null,string AuthHeader="");
    private readonly string shelfFile=Path.Combine(root,"cc-switch-providers.json");
    private static string RowId(SwitchRow row)=>row.App+":"+row.Id;
    private SwitchShelf Shelf()=>File.Exists(shelfFile)
        ? PersonalDataSchema.Read<SwitchShelf>(shelfFile,Json) : new([],null);
    private void SaveShelf(SwitchShelf value)
    {
        if(value.SchemaVersion!=PersonalDataSchema.Current)throw new InvalidDataException("接口配置版本不受支持，原文件已保留。");
        PersonalDataSchema.RequireWritable(shelfFile);
        Directory.CreateDirectory(root);
        var tmp=shelfFile+"."+Guid.NewGuid().ToString("N")+".tmp";
        try{File.WriteAllBytes(tmp,JsonSerializer.SerializeToUtf8Bytes(value,Json));File.Move(tmp,shelfFile,true);}
        finally{File.Delete(tmp);}
    }
    private async Task<T> Cli<T>(string mode,object input,CancellationToken ct)
    {
        var suite=new CompanionSuite(Path.GetDirectoryName(Path.GetFullPath(root))!,AppPaths.Home);
        var python=suite.PythonExecutable() ?? (Environment.GetEnvironmentVariable("PATH")??"").Split(Path.PathSeparator)
            .Select(p=>p.Trim('"')).Where(Path.IsPathFullyQualified).Select(p=>Path.Combine(p,"python.exe"))
            .FirstOrDefault(p=>File.Exists(p)&&!p.Contains("\\WindowsApps\\",StringComparison.OrdinalIgnoreCase))
            ??throw new InvalidDataException("导入 CC Switch 需要安装 Python 3.11 或更新版本。");
        var start=new ProcessStartInfo(python){WorkingDirectory=AppContext.BaseDirectory,UseShellExecute=false,
            CreateNoWindow=true,RedirectStandardInput=true,RedirectStandardOutput=true,RedirectStandardError=true,
            StandardOutputEncoding=Encoding.UTF8,StandardInputEncoding=new UTF8Encoding(false)};
        foreach(var a in new[]{"-I","-B","-X","utf8",Path.Combine(AppContext.BaseDirectory,"providers","cc-switch.py"),mode})start.ArgumentList.Add(a);
        using var proc=Process.Start(start)??throw new InvalidDataException("无法启动本机配置读取器。");
        using var timeout=CancellationTokenSource.CreateLinkedTokenSource(ct);timeout.CancelAfter(TimeSpan.FromSeconds(12));
        var failure=mode=="list"?"未能读取 CC Switch 配置，请检查本机数据库和 Python 版本。":"此接口配置已变化或授权不可用，请重新导入。";
        try{
            var stdout=proc.StandardOutput.ReadToEndAsync(timeout.Token);var stderr=proc.StandardError.ReadToEndAsync(timeout.Token);
            // list emits its rows without reading stdin and may already have
            // exited successfully. Only the request/response command needs input.
            if(mode!="list"){
                await proc.StandardInput.WriteAsync(JsonSerializer.Serialize(input,Json).AsMemory(),timeout.Token);
                await proc.StandardInput.FlushAsync(timeout.Token);
            }
            proc.StandardInput.Close();
            await proc.WaitForExitAsync(timeout.Token);var text=await stdout;await stderr;
            if(proc.ExitCode!=0||text.Length>4*1024*1024)throw new InvalidDataException(failure);
            return JsonSerializer.Deserialize<T>(text,Json)??throw new InvalidDataException("CC Switch 配置内容无效。");
        }catch(OperationCanceledException)when(!ct.IsCancellationRequested){throw new InvalidDataException("读取 CC Switch 配置超时，请稍后重试。");}
        catch(IOException){throw new InvalidDataException(failure);}
        finally{if(!proc.HasExited)proc.Kill(entireProcessTree:true);}
    }
    private static string[] RowModels(SwitchRow row)=>row.Models.Select(v=>v.ValueKind==JsonValueKind.Object&&v.TryGetProperty("id",out var id)&&id.ValueKind==JsonValueKind.String?id.GetString():null)
        .Where(UsableId).Cast<string>().Distinct(StringComparer.Ordinal).ToArray();
    private static readonly HashSet<string> ModelFields=new(StringComparer.Ordinal)
        {"id","name","cost","input","reasoning","contextWindow","maxTokens","thinkingLevelMap"};
    private static readonly HashSet<string> CostFields=new(StringComparer.Ordinal){"input","output","cacheRead","cacheWrite"};
    private static void CopyUnknown(JsonElement source,JsonObject target,HashSet<string> known)
    {
        if(source.ValueKind!=JsonValueKind.Object)return;
        foreach(var field in source.EnumerateObject())
            if(!known.Contains(field.Name)&&!target.ContainsKey(field.Name))target[field.Name]=JsonNode.Parse(field.Value.GetRawText());
    }
    private static JsonElement PreserveModel(JsonElement incoming,JsonElement previous)
    {
        if(incoming.ValueKind!=JsonValueKind.Object||previous.ValueKind!=JsonValueKind.Object)return incoming;
        var value=JsonNode.Parse(incoming.GetRawText())!.AsObject();
        CopyUnknown(previous,value,ModelFields);
        if(previous.TryGetProperty("cost",out var oldCost)&&oldCost.ValueKind==JsonValueKind.Object){
            var cost=value["cost"] as JsonObject;
            if(cost is null){cost=new();value["cost"]=cost;}
            CopyUnknown(oldCost,cost,CostFields);
            if(cost.Count==0)value.Remove("cost");
        }
        return JsonSerializer.SerializeToElement(value,Json);
    }
    private static SwitchRow PreserveRow(SwitchRow incoming,SwitchRow? previous)
    {
        if(previous is null)return incoming;
        var extra=new Dictionary<string,JsonElement>(previous.ExtensionData??[],StringComparer.Ordinal);
        if(incoming.ExtensionData is not null)foreach(var field in incoming.ExtensionData)extra[field.Key]=field.Value;
        var models=incoming.Models.Select(model=>{
            if(model.ValueKind!=JsonValueKind.Object||!model.TryGetProperty("id",out var id)||id.ValueKind!=JsonValueKind.String)return model;
            var old=previous.Models.FirstOrDefault(item=>item.ValueKind==JsonValueKind.Object&&item.TryGetProperty("id",out var key)&&
                key.ValueKind==JsonValueKind.String&&key.GetString()==id.GetString());
            return PreserveModel(model,old);
        }).ToArray();
        return incoming with{Models=models,ExtensionData=extra.Count>0?extra:null};
    }
    // Persisted model JSON can contain future private fields. Match the Python
    // importer's public metadata contract rather than returning raw disk data.
    private static JsonObject PublicModel(JsonElement model)
    {
        var value=new JsonObject();
        if(model.ValueKind!=JsonValueKind.Object)return value;
        foreach(var field in model.EnumerateObject()){
            var item=field.Value;
            if(field.Name is "id" or "name"&&item.ValueKind==JsonValueKind.String||
               field.Name=="reasoning"&&item.ValueKind is JsonValueKind.True or JsonValueKind.False||
               field.Name is "contextWindow" or "maxTokens"&&item.ValueKind==JsonValueKind.Number&&item.TryGetInt64(out var count)&&count>=0)
                value[field.Name]=JsonNode.Parse(item.GetRawText());
            else if(field.Name=="input"&&item.ValueKind==JsonValueKind.Array)
                value[field.Name]=new JsonArray(item.EnumerateArray().Where(v=>v.ValueKind==JsonValueKind.String).Select(v=>(JsonNode?)JsonValue.Create(v.GetString())).ToArray());
            else if(field.Name is "cost" or "thinkingLevelMap"&&item.ValueKind==JsonValueKind.Object){
                var nested=new JsonObject();
                foreach(var entry in item.EnumerateObject())
                    if(field.Name=="cost"?CostFields.Contains(entry.Name)&&entry.Value.ValueKind==JsonValueKind.Number:entry.Value.ValueKind==JsonValueKind.String)
                        nested[entry.Name]=JsonNode.Parse(entry.Value.GetRawText());
                value[field.Name]=nested;
            }
        }
        return value;
    }
    private static Provider? AsProvider(SwitchRow? row)
    {
        if(row is not {Enabled:true}||row.Api is not ("anthropic-messages" or "openai-responses" or "openai-completions")||
            !Uri.TryCreate(row.BaseUrl,UriKind.Absolute,out var uri)||!(LocalUri(row.BaseUrl,out _)||uri.Scheme=="https")||
            uri.UserInfo.Length!=0||uri.Query.Length!=0||uri.Fragment.Length!=0)return null;
        var models=RowModels(row);var preferred=models.Contains("glm-5.4")?"glm-5.4":models.Contains(row.DefaultModel)?row.DefaultModel:models.FirstOrDefault()??"";
        int? Maximum(string id){
            var entry=row.Models.FirstOrDefault(v=>v.ValueKind==JsonValueKind.Object&&v.TryGetProperty("id",out var key)&&key.ValueKind==JsonValueKind.String&&key.GetString()==id);
            return entry.ValueKind==JsonValueKind.Object&&entry.TryGetProperty("maxTokens",out var field)&&
                field.ValueKind==JsonValueKind.Number&&field.TryGetInt32(out var n)&&n>0?n:null;
        }
        return new(row.BaseUrl,row.Api,new("cc-switch",RowId(row),row.Fingerprint),preferred,models.Select(v=>new ModelId(v,Maximum(v))).ToArray());
    }
    internal object SwitchState(){
        lock(directoryLock){var shelf=Shelf();return new{selected=shelf.Selected,entries=shelf.Entries.Select(r=>new{
            key=RowId(r),r.App,r.Name,r.BaseUrl,r.Api,r.DefaultModel,r.Enabled,r.Reason,models=r.Models.Select(PublicModel).ToArray()})};}
    }
    internal async Task ImportSwitchAsync(CancellationToken ct)
    {
        var rows=await Cli<SwitchRow[]>("list",new{},ct);
        if(rows.Length==0)throw new InvalidDataException("CC Switch 没有可导入的 Codex、pi 或 Claude 配置。");
        if(rows.Any(r=>r.App is not ("claude" or "pi" or "codex")||string.IsNullOrEmpty(r.Id)||r.Models is null)||
           rows.Select(RowId).Distinct().Count()!=rows.Length)throw new InvalidDataException("CC Switch 配置目录中有无效项目。");
        lock(directoryLock){
            var old=Shelf();string? selected=old.Selected;
            if(selected!=null&&!rows.Any(r=>RowId(r)==selected&&r.Enabled))selected=null;
            if(selected==null&&!File.Exists(path))selected=rows.Where(r=>r.App=="pi"&&LocalUri(r.BaseUrl,out _)&&AsProvider(r)!=null)
                .OrderByDescending(r=>RowModels(r).Contains("glm-5.4")).Select(RowId).FirstOrDefault();
            rows=rows.Select(row=>PreserveRow(row,old.Entries.FirstOrDefault(previous=>RowId(previous)==RowId(row)))).ToArray();
            SaveShelf(old with{Entries=rows,Selected=selected});
        }
    }
    internal ModelCatalog SelectSwitch(string key){
        lock(directoryLock){var shelf=Shelf();var row=shelf.Entries.FirstOrDefault(r=>RowId(r)==key);
            var p=AsProvider(row)??throw new ArgumentException(row?.Reason is {Length:>0} why?why:"请选择已导入且支持的接口。");
            SaveShelf(shelf with{Selected=key});return CatalogFor(p);}
    }
    internal void ClearSwitch(){
        lock(directoryLock){foreach(var p in new[]{path,directoryFile,shelfFile})File.Delete(p);}
    }
    private async Task<Auth?> AuthForAsync(Provider p,CancellationToken ct)
    {
        if(p.CredentialRef.Source=="qpet-suite")return SuiteAuth(p);
        if(p.CredentialRef.Source!="cc-switch")return Credential(p) is {Length:>0} key?new(key):null;
        var pos=p.CredentialRef.Id.IndexOf(':');if(pos<1)return null;
        var auth=await Cli<Auth>("resolve",new{app=p.CredentialRef.Id[..pos],id=p.CredentialRef.Id[(pos+1)..],
            fingerprint=p.CredentialRef.Fingerprint,baseUrl=p.BaseUrl,api=p.Api},ct);
        return string.IsNullOrEmpty(auth.Key)||auth.Key.IndexOfAny(['\r','\n'])>=0?null:auth;
    }
    private static void SetAuth(HttpRequestMessage request,Auth auth,bool anthropic)
    {
        if(anthropic){request.Headers.TryAddWithoutValidation("anthropic-version",auth.Headers?.GetValueOrDefault("anthropic-version")??"2023-06-01");}
        if(auth.Key.Length==0)return;
        if(anthropic&&!string.Equals(auth.AuthHeader,"Authorization",StringComparison.OrdinalIgnoreCase))
            request.Headers.Add("x-api-key",auth.Key);
        else request.Headers.Authorization=new("Bearer",auth.Key);
        if(auth.Headers!=null)foreach(var (name,value) in auth.Headers)
            if((name.Equals("anthropic-beta",StringComparison.OrdinalIgnoreCase)||name.Equals("OpenAI-Organization",StringComparison.OrdinalIgnoreCase)||
                name.Equals("OpenAI-Project",StringComparison.OrdinalIgnoreCase))&&value.IndexOfAny(['\n','\r'])<0)
                request.Headers.TryAddWithoutValidation(name,value);
    }
}
