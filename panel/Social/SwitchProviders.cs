using System.Diagnostics;
using System.Text;
using System.Text.Json;

namespace QPet.Social;

internal sealed partial class LocalModel
{
    internal sealed record SwitchRow(string App,string Id,string Name,string BaseUrl,string Api,string DefaultModel,
        JsonElement[] Models,bool Enabled,string Reason,string Fingerprint);
    private sealed record SwitchShelf(SwitchRow[] Entries,string? Selected);
    private sealed record Auth(string Key, Dictionary<string,string>? Headers=null,string AuthHeader="");
    private readonly string shelfFile=Path.Combine(root,"cc-switch-providers.json");
    private static string RowId(SwitchRow row)=>row.App+":"+row.Id;
    private SwitchShelf Shelf()=>File.Exists(shelfFile)
        ? JsonSerializer.Deserialize<SwitchShelf>(File.ReadAllBytes(shelfFile),Json)??new([],null) : new([],null);
    private void SaveShelf(SwitchShelf value)
    {
        Directory.CreateDirectory(root);
        var tmp=shelfFile+"."+Guid.NewGuid().ToString("N")+".tmp";
        try{File.WriteAllBytes(tmp,JsonSerializer.SerializeToUtf8Bytes(value,Json));File.Move(tmp,shelfFile,true);}
        finally{File.Delete(tmp);}
    }
    private async Task<T> Cli<T>(string mode,object input,CancellationToken ct)
    {
        var suite=new CompanionSuite(Path.GetDirectoryName(Path.GetFullPath(root))!);
        var python=suite.PythonExecutable() ?? (Environment.GetEnvironmentVariable("PATH")??"").Split(Path.PathSeparator)
            .Select(p=>p.Trim('"')).Where(Path.IsPathFullyQualified).Select(p=>Path.Combine(p,"python.exe"))
            .FirstOrDefault(p=>File.Exists(p)&&!p.Contains("\\WindowsApps\\",StringComparison.OrdinalIgnoreCase))
            ??throw new InvalidDataException("导入 CC Switch 需要安装 Python 3.11 或更新版本。");
        var start=new ProcessStartInfo(python){WorkingDirectory=AppContext.BaseDirectory,UseShellExecute=false,
            CreateNoWindow=true,RedirectStandardInput=true,RedirectStandardOutput=true,RedirectStandardError=true,
            StandardOutputEncoding=Encoding.UTF8,StandardInputEncoding=new UTF8Encoding(false)};
        foreach(var a in new[]{"-I","-X","utf8",Path.Combine(AppContext.BaseDirectory,"providers","cc-switch.py"),mode})start.ArgumentList.Add(a);
        using var proc=Process.Start(start)??throw new InvalidDataException("无法启动本机配置读取器。");
        using var timeout=CancellationTokenSource.CreateLinkedTokenSource(ct);timeout.CancelAfter(TimeSpan.FromSeconds(12));
        try{
            var stdout=proc.StandardOutput.ReadToEndAsync(timeout.Token);var stderr=proc.StandardError.ReadToEndAsync(timeout.Token);
            await proc.StandardInput.WriteAsync(JsonSerializer.Serialize(input,Json));proc.StandardInput.Close();
            await proc.WaitForExitAsync(timeout.Token);var text=await stdout;await stderr;
            if(proc.ExitCode!=0||text.Length>4*1024*1024)throw new InvalidDataException(mode=="list"?"未能读取 CC Switch 配置，请检查本机数据库和 Python 版本。":"此接口配置已变化或授权不可用，请重新导入。");
            return JsonSerializer.Deserialize<T>(text,Json)??throw new InvalidDataException("CC Switch 配置内容无效。");
        }catch(OperationCanceledException)when(!ct.IsCancellationRequested){throw new InvalidDataException("读取 CC Switch 配置超时，请稍后重试。");}
        finally{if(!proc.HasExited)proc.Kill(entireProcessTree:true);}
    }
    private static string[] RowModels(SwitchRow row)=>row.Models.Select(v=>v.ValueKind==JsonValueKind.Object&&v.TryGetProperty("id",out var id)&&id.ValueKind==JsonValueKind.String?id.GetString():null)
        .Where(UsableId).Cast<string>().Distinct(StringComparer.Ordinal).ToArray();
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
            key=RowId(r),r.App,r.Name,r.BaseUrl,r.Api,r.DefaultModel,r.Enabled,r.Reason,r.Models})};}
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
            SaveShelf(new(rows,selected));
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
