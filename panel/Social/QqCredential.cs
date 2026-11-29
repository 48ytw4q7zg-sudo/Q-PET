using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Text;

namespace QPet.Social;

internal sealed record QqTokenState(bool Available,bool Configured,string Source,string Status);
internal sealed class QqCredentialException(string message):IOException(message);

internal sealed class QqCredential
{
    private const uint Generic=1,LocalMachine=2;
    private const int NotFound=1168,MaxTokenLength=2048;
    private const string InvalidToken="访问令牌须为 1 至 2048 个可打印 ASCII 字符，不能包含空白。";
    private const string Unsupported="当前系统不支持保存令牌，可使用 Q_PET_ONEBOT_TOKEN 环境变量。";
    private readonly object gate=new();
    private readonly Func<string?> environmentToken;
    internal string TargetName {get;}

    internal QqCredential(string socialRoot,Func<string?>? environmentToken=null)
    {
        var path=Path.TrimEndingDirectorySeparator(Path.GetFullPath(socialRoot));
        if(OperatingSystem.IsWindows())path=path.ToUpperInvariant();
        TargetName="Q-PET/OneBot/v1/"+Convert.ToHexString(SHA256.HashData(Encoding.UTF8.GetBytes(path)));
        this.environmentToken=environmentToken??(()=>Environment.GetEnvironmentVariable("Q_PET_ONEBOT_TOKEN"));
    }

    internal static bool ValidToken(string? token)=>token is {Length:>=1 and <=MaxTokenLength}&&token.All(c=>c is >= '!' and <= '~');

    // Only the socket receives the secret. State() never contains it, even on failure.
    internal string? Read()
    {
        lock(gate){
            var saved=ReadSaved(out var state);
            if(saved is not null)return saved;
            var fallback=ReadEnvironment(out var invalid);
            if(fallback is not null)return fallback;
            if(invalid)throw new QqCredentialException("Q_PET_ONEBOT_TOKEN 格式无效，请使用无空白的可打印 ASCII 令牌。");
            if(state is SavedState.Invalid or SavedState.Unavailable)throw new QqCredentialException("无法读取已保存的 OneBot 访问令牌，请重新保存或清除。");
            return null;
        }
    }

    internal QqTokenState State()
    {
        lock(gate){
            var saved=ReadSaved(out var state);
            var available=state is not (SavedState.Unsupported or SavedState.Unavailable);
            if(saved is not null)return new(available,true,"credential-manager","已配置 Windows 凭据管理器中的访问令牌，令牌不会回显。");
            var fallback=ReadEnvironment(out var invalid);
            if(fallback is not null)return new(available,true,"environment",state switch{
                SavedState.Unsupported=>"当前使用 Q_PET_ONEBOT_TOKEN 环境变量；此系统不支持保存令牌。",
                SavedState.Unavailable=>"凭据存储不可用，当前使用 Q_PET_ONEBOT_TOKEN 环境变量。",
                SavedState.Invalid=>"已保存的令牌不可用，当前使用 Q_PET_ONEBOT_TOKEN 环境变量。",
                _=>"当前使用 Q_PET_ONEBOT_TOKEN 环境变量；清除保存的令牌不会移除此环境变量。"});
            if(invalid)return new(available,false,"none","Q_PET_ONEBOT_TOKEN 格式无效，请使用无空白的可打印 ASCII 令牌。");
            return new(available,false,"none",state switch{
                SavedState.Unsupported=>Unsupported,
                SavedState.Unavailable=>"无法访问 Windows 凭据管理器，可检查当前用户登录状态后重试。",
                SavedState.Invalid=>"已保存的访问令牌不可用，请重新保存或清除。",
                _=>"尚未配置访问令牌；若 OneBot 未设置令牌，可留空。"});
        }
    }

    internal QqTokenState Save(string token)
    {
        if(!ValidToken(token))throw new ArgumentException(InvalidToken);
        lock(gate){
            if(!OperatingSystem.IsWindows())throw new QqCredentialException(Unsupported);
            try{WriteSaved(token);}
            catch(Exception e) when(NativeUnavailable(e)){throw new QqCredentialException("无法保存 OneBot 访问令牌，请检查 Windows 凭据管理器后重试。");}
            return State();
        }
    }

    internal QqTokenState Clear()
    {
        lock(gate){
            if(!OperatingSystem.IsWindows())throw new QqCredentialException(Unsupported);
            try{
                if(!CredDeleteW(TargetName,Generic,0)&&Marshal.GetLastPInvokeError()!=NotFound)
                    throw new QqCredentialException("无法清除 OneBot 访问令牌，请检查 Windows 凭据管理器后重试。");
            }catch(Exception e) when(NativeUnavailable(e)){throw new QqCredentialException("无法清除 OneBot 访问令牌，请检查 Windows 凭据管理器后重试。");}
            return State();
        }
    }

    private string? ReadEnvironment(out bool invalid)
    {
        string? value;
        try{value=environmentToken();}
        catch(System.Security.SecurityException){invalid=true;return null;}
        invalid=!string.IsNullOrEmpty(value)&&!ValidToken(value);
        return ValidToken(value)?value:null;
    }

    private enum SavedState {Missing,Present,Invalid,Unavailable,Unsupported}
    private string? ReadSaved(out SavedState state)
    {
        if(!OperatingSystem.IsWindows()){state=SavedState.Unsupported;return null;}
        try{return ReadSavedCore(out state);}
        catch(Exception e) when(NativeUnavailable(e)){state=SavedState.Unavailable;return null;}
    }

    private string? ReadSavedCore(out SavedState state)
    {
        IntPtr pointer=IntPtr.Zero,blob=IntPtr.Zero;
        byte[]? bytes=null;var size=0;
        try{
            if(!CredReadW(TargetName,Generic,0,out pointer)){
                state=Marshal.GetLastPInvokeError()==NotFound?SavedState.Missing:SavedState.Unavailable;return null;
            }
            if(pointer==IntPtr.Zero){state=SavedState.Unavailable;return null;}
            var credential=Marshal.PtrToStructure<NativeCredential>(pointer);
            if(credential.Type!=Generic||credential.CredentialBlobSize is <1 or >MaxTokenLength||credential.CredentialBlob==IntPtr.Zero){state=SavedState.Invalid;return null;}
            blob=credential.CredentialBlob;size=(int)credential.CredentialBlobSize;
            bytes=new byte[size];Marshal.Copy(blob,bytes,0,size);
            if(bytes.Any(b=>b is <33 or >126)){state=SavedState.Invalid;return null;}
            state=SavedState.Present;return Encoding.ASCII.GetString(bytes);
        }finally{
            if(bytes is not null)CryptographicOperations.ZeroMemory(bytes);
            try{ZeroBlob(blob,size);}finally{if(pointer!=IntPtr.Zero)CredFree(pointer);}
        }
    }

    private void WriteSaved(string token)
    {
        // Generic credentials use an application-defined blob. ASCII keeps 2048 characters
        // within WinCred's 2560-byte blob limit; no null terminator is stored.
        var bytes=Encoding.ASCII.GetBytes(token);var pointer=IntPtr.Zero;
        try{
            pointer=Marshal.AllocHGlobal(bytes.Length);Marshal.Copy(bytes,0,pointer,bytes.Length);
            var credential=new NativeCredential{Type=Generic,TargetName=TargetName,Comment="Q-PET OneBot v11 access token",
                CredentialBlobSize=(uint)bytes.Length,CredentialBlob=pointer,Persist=LocalMachine,UserName="Q-PET"};
            if(!CredWriteW(ref credential,0))throw new QqCredentialException("无法保存 OneBot 访问令牌，请检查 Windows 凭据管理器后重试。");
        }finally{
            CryptographicOperations.ZeroMemory(bytes);
            try{ZeroBlob(pointer,bytes.Length);}finally{if(pointer!=IntPtr.Zero)Marshal.FreeHGlobal(pointer);}
        }
    }

    private static void ZeroBlob(IntPtr pointer,int size)
    {if(pointer!=IntPtr.Zero)for(var i=0;i<size;i++)Marshal.WriteByte(pointer,i,0);}

    private static bool NativeUnavailable(Exception e)=>e is DllNotFoundException or EntryPointNotFoundException or
        BadImageFormatException or MarshalDirectiveException or SEHException or System.Security.SecurityException;

    [StructLayout(LayoutKind.Sequential,CharSet=CharSet.Unicode)]
    private struct NativeCredential
    {
        internal uint Flags;
        internal uint Type;
        [MarshalAs(UnmanagedType.LPWStr)]internal string? TargetName;
        [MarshalAs(UnmanagedType.LPWStr)]internal string? Comment;
        internal System.Runtime.InteropServices.ComTypes.FILETIME LastWritten;
        internal uint CredentialBlobSize;
        internal IntPtr CredentialBlob;
        internal uint Persist;
        internal uint AttributeCount;
        internal IntPtr Attributes;
        [MarshalAs(UnmanagedType.LPWStr)]internal string? TargetAlias;
        [MarshalAs(UnmanagedType.LPWStr)]internal string? UserName;
    }

    [DllImport("Advapi32.dll",CharSet=CharSet.Unicode,ExactSpelling=true,SetLastError=true)]
    [DefaultDllImportSearchPaths(DllImportSearchPath.System32)]
    [return:MarshalAs(UnmanagedType.Bool)]
    private static extern bool CredReadW(string target,uint type,uint flags,out IntPtr credential);

    [DllImport("Advapi32.dll",CharSet=CharSet.Unicode,ExactSpelling=true,SetLastError=true)]
    [DefaultDllImportSearchPaths(DllImportSearchPath.System32)]
    [return:MarshalAs(UnmanagedType.Bool)]
    private static extern bool CredWriteW([In]ref NativeCredential credential,uint flags);

    [DllImport("Advapi32.dll",CharSet=CharSet.Unicode,ExactSpelling=true,SetLastError=true)]
    [DefaultDllImportSearchPaths(DllImportSearchPath.System32)]
    [return:MarshalAs(UnmanagedType.Bool)]
    private static extern bool CredDeleteW(string target,uint type,uint flags);

    [DllImport("Advapi32.dll",ExactSpelling=true)]
    [DefaultDllImportSearchPaths(DllImportSearchPath.System32)]
    private static extern void CredFree(IntPtr buffer);
}
