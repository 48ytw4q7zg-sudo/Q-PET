using System.Diagnostics;
using System.Runtime.InteropServices;
using System.Text;
using System.Text.Json;

namespace QPet.Social;

internal sealed class AgentTurnException(string message):IOException(message);

internal static class AgentTurn
{
    private static readonly SemaphoreSlim Slots=new(2,2);
    private static readonly string Npm=Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ApplicationData),"npm");
    private static string? PackageEntry(string owner,string package,string command)
    {
        var dir=Path.Combine(Npm,"node_modules",owner,package);
        var manifest=Path.Combine(dir,"package.json");
        if(!File.Exists(manifest))return null;
        try{
            using var doc=JsonDocument.Parse(File.ReadAllBytes(manifest));
            if(!doc.RootElement.TryGetProperty("bin",out var bin))return null;
            var entry=bin.ValueKind==JsonValueKind.String?bin.GetString():
                bin.ValueKind==JsonValueKind.Object && bin.TryGetProperty(command,out var value)&&value.ValueKind==JsonValueKind.String?value.GetString():null;
            if(string.IsNullOrWhiteSpace(entry)||Path.IsPathRooted(entry))return null;
            var full=Path.GetFullPath(Path.Combine(dir,entry));
            return full.StartsWith(dir+Path.DirectorySeparatorChar,StringComparison.OrdinalIgnoreCase)&&File.Exists(full)?full:null;
        }catch(Exception e)when(e is IOException or UnauthorizedAccessException or JsonException or ArgumentException){return null;}
    }
    private static string? Executable(string name)
    {
        foreach(var dir in (Environment.GetEnvironmentVariable("PATH")??"").Split(Path.PathSeparator))
        {
            var clean=dir.Trim().Trim('"');
            if(!Path.IsPathFullyQualified(clean))continue;
            var file=Path.Combine(clean,name);
            if(File.Exists(file))return file;
        }
        return null;
    }
    private static (string? Command,string? Script,bool Pic) CodexBinary()
    {
        var arch=RuntimeInformation.OSArchitecture==Architecture.Arm64?("arm64","aarch64"):("x64","x86_64");
        var file=Path.Combine(Npm,"node_modules","@openai","codex","node_modules","@openai","codex-win32-"+arch.Item1,
            "vendor",arch.Item2+"-pc-windows-msvc","bin","codex.exe");
        var binary=File.Exists(file)?file:Executable("codex.exe");
        if(binary is not null)return(binary,null,false);
        var entry=PackageEntry("@openai","codex","codex");
        return entry is not null?(Executable("node.exe"),entry,false):(null,null,false);
    }
    private static (string? Command,string? Script,bool Pic) PiBinary()
    {
        var pic=Path.Combine(Npm,"pic.ps1");
        var systemPs=Path.Combine(Environment.SystemDirectory,"WindowsPowerShell","v1.0","powershell.exe");
        var manual=Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.UserProfile),".codex","AGENTS.md");
        var package=PackageEntry("@earendil-works","pi-coding-agent","pi")??PackageEntry("@mariozechner","pi-coding-agent","pi");
        if(package is null)return(null,null,false);
        if(File.Exists(pic)&&File.Exists(manual)&&File.Exists(systemPs)&&File.Exists(Path.Combine(Npm,"pi.cmd")))
            return(Executable("pwsh.exe")??systemPs,pic,true);
        return(Executable("node.exe"),package,false);
    }
    internal static object Available()=>new{proxy=true,pi=PiBinary().Command is not null,codex=CodexBinary().Command is not null};

    internal static async Task<string> RunAsync(string root,string backend,string model,string system,string input,
        Func<string,CancellationToken,Task<ProviderReply>> generate,CancellationToken ct,int maxTokens=4096)
    {
        if(!LocalModel.UsableId(model))throw new ArgumentException("本机 Agent 无法使用这个模型 ID。");
        var (command,script,pic)=backend switch{
            "pi"=>PiBinary(),"codex"=>CodexBinary(),_=>throw new ArgumentException("未知 Agent。")};
        if(command is null)throw new InvalidOperationException("选定的本机 Agent 尚未安装。");
        await Slots.WaitAsync(ct);
        var dir=Path.Combine(root,"agent-turns",Guid.NewGuid().ToString("N"));
        try
        {
            var cwd=Directory.CreateDirectory(Path.Combine(dir,"workspace")).FullName;
            await using var relay=await AgentRelay.OpenAsync(backend,model,input,generate,ct);
            var start=new ProcessStartInfo(command){WorkingDirectory=cwd,UseShellExecute=false,CreateNoWindow=true,
                RedirectStandardInput=true,RedirectStandardOutput=true,RedirectStandardError=true,
                StandardInputEncoding=new UTF8Encoding(false),StandardOutputEncoding=Encoding.UTF8,StandardErrorEncoding=Encoding.UTF8};
            start.Environment.Clear();
            foreach(var key in new[]{"SystemRoot","WINDIR","SystemDrive","ProgramFiles","ProgramFiles(x86)","ProgramW6432",
                "ProgramData","ALLUSERSPROFILE","USERPROFILE","APPDATA","LOCALAPPDATA","PATH","PATHEXT","COMSPEC","TEMP","TMP",
                "USERNAME","USERDOMAIN","PROCESSOR_ARCHITECTURE","NUMBER_OF_PROCESSORS","HOMEDRIVE","HOMEPATH","LANG","TZ"})
                if(Environment.GetEnvironmentVariable(key) is {} value)start.Environment[key]=value;
            start.Environment["NO_PROXY"]="127.0.0.1,localhost,::1";
            start.Environment["Q_PET_TURN_TOKEN"]=relay.Ticket;
            var promptFile=Path.Combine(dir,"persona.txt");
            await File.WriteAllTextAsync(promptFile,system,ct);
            if(backend=="pi")PreparePi(start,script!,pic,dir,model,promptFile,relay.Url,maxTokens);
            else {if(script is not null)Args(start,script);PrepareCodex(start,dir,model,promptFile,relay.Url);}
            string reply;
            try{reply=await ExecuteAsync(start,input,backend,ct);}
            catch(Exception e) when(e is InvalidOperationException or InvalidDataException){throw new AgentTurnException(relay.Stage);}
            if(!relay.Answered)throw new InvalidDataException("本轮未调用绑定的本机模型。");
            return reply;
        }
        finally
        {
            try{if(Directory.Exists(dir))Directory.Delete(dir,true);}
            finally{Slots.Release();}
        }
    }
    private static void Args(ProcessStartInfo start,params string[] args){foreach(var arg in args)start.ArgumentList.Add(arg);}

    private static void PreparePi(ProcessStartInfo start,string script,bool pic,string dir,string model,string prompt,string baseUrl,int maxTokens)
    {
        var agent=Directory.CreateDirectory(Path.Combine(dir,"pi")).FullName;
        var entry=new{name="Q-PET",baseUrl,api="anthropic-messages",apiKey="$Q_PET_TURN_TOKEN",
            models=new[]{new{id=model,name=model,reasoning=false,input=new[]{"text"},contextWindow=65536,maxTokens=Math.Clamp(maxTokens,1,32768),
                cost=new{input=0,output=0,cacheRead=0,cacheWrite=0}}}};
        File.WriteAllText(Path.Combine(agent,"models.json"),JsonSerializer.Serialize(new{providers=new Dictionary<string,object>{{"qpet-local",entry}}}));
        start.Environment["PI_CODING_AGENT_DIR"]=agent;
        start.Environment["PI_SKIP_VERSION_CHECK"]="1";
        if(pic)
        {
            var bridge=Path.Combine(dir,"pic-bridge.json");
            File.WriteAllText(bridge,JsonSerializer.Serialize(new{env=new{ANTHROPIC_BASE_URL=baseUrl,ANTHROPIC_AUTH_TOKEN="PROXY_MANAGED",ANTHROPIC_DEFAULT_SONNET_MODEL=model}}));
            start.Environment["PIC_AGENT_DIR"]=agent;start.Environment["PIC_SETTINGS"]=bridge;
            Args(start,"-NoLogo","-NoProfile","-NonInteractive","-File",script,"--no-update");
        }
        else Args(start,script);
        Args(start,"--provider","qpet-local","--model",model,"--thinking","off","--mode","json","--no-session",
            "--no-tools","--no-mcp","--no-extensions","--no-skills","--no-prompt-templates","--no-themes","--no-context-files",
            "--system-prompt",prompt,"--print");
    }
    private static void PrepareCodex(ProcessStartInfo start,string dir,string model,string prompt,string baseUrl)
    {
        var home=Directory.CreateDirectory(Path.Combine(dir,"codex")).FullName;
        start.Environment["CODEX_HOME"]=home;
        var config=string.Join('\n',
            "model_provider = \"qpet\"","model = "+JsonSerializer.Serialize(model),
            "model_instructions_file = "+JsonSerializer.Serialize(prompt),"approval_policy = \"never\"","sandbox_mode = \"read-only\"",
            "project_doc_max_bytes = 0","web_search = \"disabled\"","check_for_update_on_startup = false",
            "[analytics]","enabled = false","[feedback]","enabled = false",
            "[features]","shell_tool = false","unified_exec = false","shell_snapshot = false","apps = false","plugins = false",
            "hooks = false","multi_agent = false","multi_agent_v2 = false","[model_providers.qpet]","name = \"Q-PET local\"",
            "wire_api = \"responses\"","base_url = "+JsonSerializer.Serialize(baseUrl+"/v1"),"env_key = \"Q_PET_TURN_TOKEN\"",
            "requires_openai_auth = false","supports_websockets = false","request_max_retries = 0","stream_max_retries = 0","");
        File.WriteAllText(Path.Combine(home,"config.toml"),config);
        Args(start,"exec","--ephemeral","--skip-git-repo-check","--sandbox","read-only","--color","never","--json","-");
    }
    private static async Task<string> ExecuteAsync(ProcessStartInfo start,string input,string backend,CancellationToken ct)
    {
        using var process=Process.Start(start)??throw new InvalidOperationException("Agent 无法启动。");
        using var cancel=ct.Register(()=>{try{process.Kill(true);}catch(InvalidOperationException){}catch(System.ComponentModel.Win32Exception){}});
        var stdout=DrainAsync(process.StandardOutput,1024*1024);
        var stderr=DrainAsync(process.StandardError,0);
        try
        {
            await process.StandardInput.WriteLineAsync(input.AsMemory(),ct);process.StandardInput.Close();
            await process.WaitForExitAsync(ct);
            await stderr;var events=await stdout;
            if(process.ExitCode!=0)throw new InvalidOperationException("本机 Agent 退出时报告错误。");
            string? answer=null;
            foreach(var line in events.Split('\n',StringSplitOptions.RemoveEmptyEntries))
            {
                if(!line.StartsWith('{'))continue;
                using var doc=JsonDocument.Parse(line);var e=doc.RootElement;
                if(!e.TryGetProperty("type",out var eventType))continue;
                var type=eventType.GetString();
                if(backend=="pi"&&type=="message_end"&&e.TryGetProperty("message",out var pi)&&pi.GetProperty("role").GetString()=="assistant"&&
                    pi.TryGetProperty("stopReason",out var stop)&&stop.GetString()=="stop")
                    answer=string.Concat(pi.GetProperty("content").EnumerateArray().Where(x=>x.GetProperty("type").GetString()=="text").Select(x=>x.GetProperty("text").GetString()));
                if(backend=="codex"&&type=="item.completed"&&e.TryGetProperty("item",out var item)&&item.GetProperty("type").GetString()=="agent_message")
                    answer=item.GetProperty("text").GetString();
                if(type is "turn.failed" or "error")throw new InvalidOperationException("本机 Agent 未完成回复。");
            }
            return !string.IsNullOrWhiteSpace(answer)?answer:throw new InvalidDataException("Agent 没有给出最终文字。");
        }
        finally
        {
            if(!process.HasExited){try{process.Kill(true);}catch(InvalidOperationException){}await process.WaitForExitAsync();}
            await Task.WhenAll(stdout,stderr);
        }
    }
    private static async Task<string> DrainAsync(StreamReader reader,int capacity)
    {
        var buf=new char[8192];var output=new StringBuilder();
        int n;
        while((n=await reader.ReadAsync(buf.AsMemory()))!=0)
        {
            if(capacity==0)continue;
            if(output.Length+n<=capacity)output.Append(buf,0,n);
            else if(output.Length<=capacity)output.Append(' ',capacity+1-output.Length);
        }
        if(capacity>0&&output.Length>capacity)throw new InvalidDataException("Agent 输出过大。");
        return output.ToString();
    }
}
