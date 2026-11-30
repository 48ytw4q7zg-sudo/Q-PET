using System.Diagnostics;

namespace QPet;

internal static class DesktopLauncher
{
    internal static string DirectoryPath=>AppPaths.Desktop;
    internal static string Electron=>Path.Combine(DirectoryPath,"node_modules","electron","dist","electron.exe");
    internal static bool Installed
    {
        get
        {
            try { var selected=ProgramGeneration.Resolve(AppPaths.Home,verifyFiles:false);return selected is not null&&File.Exists(selected.Electron); }
            catch(Exception e)when(e is IOException or InvalidDataException or ArgumentException or System.Text.Json.JsonException or SuiteOperationException){return false;}
        }
    }
    internal static bool Open()
    {
        var selected=ProgramGeneration.Resolve(AppPaths.Home);
        if(selected is null||!File.Exists(selected.Electron))return false;
        var info=new ProcessStartInfo(selected.Electron){UseShellExecute=false,WorkingDirectory=selected.Desktop};
        info.Environment["Q_PET_HOME"]=selected.Home;
        info.Environment["DOTNET_ROOT"]=Path.GetDirectoryName(selected.Dotnet)!;
        if(selected.Root.Length>0)info.Environment["Q_PET_SUITE_ROOT"]=selected.Root;
        info.ArgumentList.Add(selected.Desktop);using var handle=Process.Start(info);return handle is not null;
    }
}
