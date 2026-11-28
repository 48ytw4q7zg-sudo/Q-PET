using System.Diagnostics;

namespace QPet;

internal static class DesktopLauncher
{
    internal static string DirectoryPath=>Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),"Q-PET","desktop");
    internal static string Electron=>Path.Combine(DirectoryPath,"node_modules","electron","dist","electron.exe");
    internal static bool Installed=>File.Exists(Electron)&&File.Exists(Path.Combine(DirectoryPath,"runtime.json"));
    internal static bool Open()
    {
        if(!Installed)return false;
        var info=new ProcessStartInfo(Electron){UseShellExecute=true,WorkingDirectory=DirectoryPath};
        info.ArgumentList.Add(DirectoryPath);using var handle=Process.Start(info);return handle is not null;
    }
}
