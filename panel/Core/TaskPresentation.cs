using System.Text.Json;
using System.Text.RegularExpressions;
using QPet.Social;

namespace QPet.Core;

internal static partial class TaskPresentation
{
    [GeneratedRegex(@"(?i)<(?:/?[a-z_][\w:-]*(?:\s|/?>))|^\s*#\s*(?:AGENTS\.md|Files mentioned)|Read the Codex goal objective file|^\s*LANE_SUBTASK\b")]
    private static partial Regex Infrastructure();
    [GeneratedRegex(@"(?i)(?:api[_-]?key|authori[sz]ation|bearer\s|(?:access|refresh|auth)[_-]?token|password|passwd|secret|credential|github_pat_|gh[pousr]_|sk-(?:local-|[a-z0-9]{6})|-----BEGIN|\.env\b|auth\.json|set-cookie|cookie\s*[:=]|(?:-|/)p(?:ass)?\s+\S+|eyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+)")]
    private static partial Regex SensitiveCommand();
    [GeneratedRegex(@"[ \t\r\n]+")]
    private static partial Regex Spaces();
    [GeneratedRegex("""(?is)\bcmd\s*[:=]\s*(?:\x60(?<back>(?:\\.|[^\x60\\])*)\x60|"(?<dbl>(?:\\.|[^"\\])*)"|'(?<single>(?:\\.|[^'\\])*)')""")]
    private static partial Regex WrappedCommand();
    internal static string? Title(string? text){
        if(string.IsNullOrWhiteSpace(text)||text.Length>12000)return null;
        const string marker="## My request:";
        var mark=text.LastIndexOf(marker,StringComparison.OrdinalIgnoreCase);
        if(mark>=0)text=text[(mark+marker.Length)..];
        text=text.Trim();if(text.StartsWith("/goal ",StringComparison.OrdinalIgnoreCase))text=text[6..].Trim();
        if(Infrastructure().IsMatch(text))return null;
        var safe=TaskText.SafeTitle(text);return safe==TaskText.Generic?null:safe;
    }
    internal static string? Command(string? text){
        if(string.IsNullOrWhiteSpace(text)||text.Length>16384)return null;
        text=text.Trim();
        if(SensitiveCommand().IsMatch(text)||CompanionMemory.Sanitize(text)!=text)return "正在运行命令（已隐藏敏感参数）";
        var clean=Spaces().Replace(text," ");
        clean=new string(clean.Where(c=>!char.IsControl(c)&&c is not ('\u202e' or '\u202d' or '\u2066' or '\u2067' or '\u2068' or '\u2069')).ToArray());
        return "正在运行 "+(clean.Length>600?clean[..600]+"…":clean);
    }
    internal static string? CodexCommand(JsonElement p,string? name){
        static string? Read(JsonElement obj,string k)=>obj.ValueKind==JsonValueKind.Object&&obj.TryGetProperty(k,out var n)&&n.ValueKind==JsonValueKind.String?n.GetString():null;
        if(p.TryGetProperty("command",out var raw)){
            if(raw.ValueKind==JsonValueKind.String)return Command(raw.GetString());
            if(raw.ValueKind==JsonValueKind.Array){var parts=raw.EnumerateArray().Where(v=>v.ValueKind==JsonValueKind.String).Select(v=>v.GetString()).ToArray();
                if(parts.Length>0)return Command(parts.Length>=3&&parts[^2] is "-Command" or "-c" or "-lc"?parts[^1]:string.Join(" ",parts));}
        }
        if(name?.Split('.').Last() is not ("exec_command" or "exec" or "bash" or "shell" or "shell_command"))return null;
        if(p.TryGetProperty("arguments",out var args)){
            if(args.ValueKind==JsonValueKind.Object)return Command(Read(args,"cmd")??Read(args,"command"));
            if(args.ValueKind==JsonValueKind.String&&args.GetString() is {Length:>0 and <=32768} json){
                try{using var arg=JsonDocument.Parse(json);return Command(Read(arg.RootElement,"cmd")??Read(arg.RootElement,"command"));}catch(JsonException){}
            }
        }
        if(Read(p,"input") is not {Length:>0 and <=32768} js||!js.Contains("exec_command",StringComparison.Ordinal))return null;
        var match=WrappedCommand().Match(js);if(!match.Success)return null;
        foreach(var k in new[]{"back","dbl","single"})if(match.Groups[k].Success)return Command(match.Groups[k].Value.Replace("\\n","\n").Replace("\\r","\r"));
        return null;
    }
}

internal sealed class CodexSessionTitles(string sessions)
{
    private readonly string file=Path.Combine(Path.GetDirectoryName(Path.GetFullPath(sessions))!,"session_index.jsonl");
    private DateTimeOffset next;private (long,DateTime) stamp;
    private Dictionary<string,string> names=new(StringComparer.OrdinalIgnoreCase);
    internal void Refresh(DateTimeOffset now){
        if(now<next)return;next=now.AddSeconds(4);
        try{
            var f=new FileInfo(file);if(!f.Exists){names.Clear();stamp=default;return;}
            var latest=(f.Length,f.LastWriteTimeUtc);if(latest==stamp)return;
            using var stream=new FileStream(file,FileMode.Open,FileAccess.Read,FileShare.ReadWrite|FileShare.Delete);
            var clipped=stream.Length>2*1024*1024;if(clipped)stream.Position=stream.Length-2*1024*1024;
            using var reader=new StreamReader(stream);if(clipped)reader.ReadLine();
            var fresh=new Dictionary<string,string>(StringComparer.OrdinalIgnoreCase);
            while(reader.ReadLine() is {} line){
                if(line.Length is 0 or >16384)continue;
                try{using var doc=JsonDocument.Parse(line);var entry=doc.RootElement;
                    if(entry.ValueKind==JsonValueKind.Object&&entry.TryGetProperty("id",out var id)&&id.ValueKind==JsonValueKind.String&&
                       entry.TryGetProperty("thread_name",out var title)&&title.ValueKind==JsonValueKind.String&&
                       Guid.TryParse(id.GetString(),out var tid)&&TaskPresentation.Title(title.GetString()) is {} name)fresh[tid.ToString()]=name;}
                catch(JsonException){}
            }
            names=fresh;stamp=latest;
        }catch(Exception e) when(e is IOException or UnauthorizedAccessException){}
    }
    internal string? Get(string fileName){
        var name=Path.GetFileNameWithoutExtension(fileName);
        return name.Length>=36&&Guid.TryParse(name[^36..],out var id)?names.GetValueOrDefault(id.ToString()):null;
    }
}
