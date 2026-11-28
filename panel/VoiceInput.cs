using System.Diagnostics;
using System.Text;
using System.Text.Json;

namespace QPet;

internal static class VoiceInput
{
    private static readonly SemaphoreSlim Capture=new(1,1);
    internal static async Task<IResult> ListenAsync(CancellationToken ct)
    {
        if(!await Capture.WaitAsync(0,ct))return Results.Conflict(new{error="已有一次录音正在进行。"});
        try{
            var exe=Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.System),"WindowsPowerShell","v1.0","powershell.exe");
            var info=new ProcessStartInfo(exe){UseShellExecute=false,CreateNoWindow=true,WindowStyle=ProcessWindowStyle.Hidden,
                RedirectStandardOutput=true,RedirectStandardError=true,StandardOutputEncoding=Encoding.UTF8};
            foreach(var a in new[]{"-NoLogo","-NoProfile","-NonInteractive","-File",Path.Combine(AppContext.BaseDirectory,"voice","Listen.ps1")})info.ArgumentList.Add(a);
            using var proc=Process.Start(info)??throw new IOException("无法启动本机录音识别。");
            using var time=CancellationTokenSource.CreateLinkedTokenSource(ct);time.CancelAfter(TimeSpan.FromSeconds(16));
            try{
                var output=proc.StandardOutput.ReadToEndAsync(time.Token);var err=proc.StandardError.ReadToEndAsync(time.Token);
                await Task.WhenAll(proc.WaitForExitAsync(time.Token),output,err);
                if(proc.ExitCode!=0)return Results.UnprocessableEntity(new{error="请检查 Windows 离线语音包和麦克风权限。"});
                using var doc=JsonDocument.Parse(await output);
                var text=doc.RootElement.TryGetProperty("text",out var v)?v.GetString():null;
                return string.IsNullOrWhiteSpace(text)?Results.UnprocessableEntity(new{error="没有听清，可重录或输入文字。"}):Results.Ok(new{text});
            }catch(OperationCanceledException){if(!proc.HasExited)proc.Kill(entireProcessTree:true);ct.ThrowIfCancellationRequested();return Results.UnprocessableEntity(new{error="录音已超时。"});}
        }finally{Capture.Release();}
    }
}
