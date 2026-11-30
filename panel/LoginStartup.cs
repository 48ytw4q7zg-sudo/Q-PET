using System.Runtime.InteropServices;
using Microsoft.Win32;

namespace QPet;

internal sealed record StartupState(bool Available,bool Enabled,string Status);

internal static class LoginStartup
{
    private const string Name="Q-PET Desktop.lnk";
    private static readonly object Gate=new();
    private static string? Isolated=>Environment.GetEnvironmentVariable("Q_PET_DATA_DIR");
    private static string Folder=>Isolated is {Length:>0} isolated?Path.Combine(Path.GetFullPath(isolated),"startup-shortcuts"):
        Environment.GetFolderPath(Environment.SpecialFolder.Startup);
    private static string Link=>Path.Combine(Folder,Name);
    // Keep the shortcut bound to the retained home launcher, which resolves
    // the active program every time instead of pinning a candidate directory.
    private static string DesktopDirectory=>Path.Combine(AppPaths.Home,"desktop");
    private static string Electron=>Path.Combine(DesktopDirectory,"node_modules","electron","dist","electron.exe");
    private static string Arguments=>"\""+DesktopDirectory+"\" --qpet-login";

    private static bool Shortcut(string path,bool create)
    {
        var type=Type.GetTypeFromProgID("WScript.Shell",true)!;
        dynamic shell=Activator.CreateInstance(type)!;
        try{
            dynamic link=shell.CreateShortcut(path);
            try{
                if(create){
                    link.TargetPath=Electron;link.Arguments=Arguments;link.WorkingDirectory=DesktopDirectory;
                    link.Description="Q-PET desktop companion";link.IconLocation=Path.Combine(DesktopDirectory,"icon.ico");link.Save();
                }
                return string.Equals((string)link.TargetPath,Electron,StringComparison.OrdinalIgnoreCase) &&
                    string.Equals((string)link.Arguments,Arguments,StringComparison.Ordinal);
            }finally{Marshal.FinalReleaseComObject(link);}
        }finally{Marshal.FinalReleaseComObject(shell);}
    }

    internal static StartupState State()
    {
        lock(Gate){
            if(!OperatingSystem.IsWindows())return new(false,false,"开机自启动仅支持 Windows。");
            if(!DesktopLauncher.Installed)return new(false,false,"安装桌面分身后可启用开机自启动。");
            try{
                if(Isolated is not {Length:>0} && new CompanionSuite(Path.Combine(
                    Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),"Q-PET")).Installed)
                    return new(false,false,"当前由「统一组件」管理整套登录启动，请到该页面启用或关闭。");
                if(!Path.IsPathFullyQualified(Folder))return new(false,false,"无法找到当前用户的启动文件夹。");
                if(!File.Exists(Link))return new(true,false,"Windows 登录时自动启动已关闭。");
                if(!Shortcut(Link,false))return new(false,false,"同名启动项属于其他程序。");
                if(Isolated is not {Length:>0}){
                    using var key=Registry.CurrentUser.OpenSubKey(@"Software\Microsoft\Windows\CurrentVersion\Explorer\StartupApproved\StartupFolder");
                    if(key?.GetValue(Name) is byte[] {Length:>0} flag && flag[0] is 3 or 7)
                        return new(true,false,"Windows 已禁用该项，可在任务管理器的「启动应用」中启用。");
                }
                return new(true,true,"Windows 登录后启动分身和本地服务。");
            }catch(Exception e) when(e is COMException or IOException or UnauthorizedAccessException or System.Security.SecurityException){
                return new(false,false,"无法读取当前用户的启动项。");
            }
        }
    }
    internal static StartupState Set(bool enabled)
    {
        lock(Gate){
            var state=State();
            if(!state.Available)throw new ArgumentException(state.Status);
            if(enabled && !File.Exists(Link))
            {
                Directory.CreateDirectory(Folder);
                if(!Shortcut(Link,true))throw new IOException("Windows 启动项创建失败。");
            }
            else if(!enabled && File.Exists(Link))
            {
                if(!Shortcut(Link,false))throw new ArgumentException("启动项归属已变更。");
                File.Delete(Link);
            }
            return State();
        }
    }
}
