using System.Text.Json;
using QPet.Social;

internal static class QqCredentialChecks
{
    internal static void Run(string root,Action<bool,string> check)
    {
        // Each run gets an isolated Credential Manager target; never reads the user's Q-PET target.
        var directory=Path.Combine(root,"qq-credential-"+Guid.NewGuid().ToString("N"));
        var credential=new QqCredential(directory,()=>null);
        var same=new QqCredential(Path.Combine(directory,"."),()=>null);
        var other=new QqCredential(directory+"-other",()=>null);
        check(credential.TargetName==same.TargetName&&credential.TargetName!=other.TargetName,"OneBot credential targets are stable and isolate data directories");
        check(QqCredential.ValidToken("!")&&QqCredential.ValidToken(new string('~',2048)),"OneBot accepts printable ASCII token boundaries");
        check(new string?[]{null,""," ","has space","tab\tvalue","line\nvalue","return\rvalue","\u007f","令牌",new string('x',2049)}.All(v=>!QqCredential.ValidToken(v)),
            "OneBot rejects empty, whitespace, non-ASCII and oversized tokens");
        const string testSecret="QPet-Test-Only-Token_123";
        var fallback=new QqCredential(directory,()=>testSecret);
        var stateJson=JsonSerializer.Serialize(fallback.State(),new JsonSerializerOptions(JsonSerializerDefaults.Web));
        using(var doc=JsonDocument.Parse(stateJson)){
            var keys=doc.RootElement.EnumerateObject().Select(p=>p.Name).Order().ToArray();
            check(keys.SequenceEqual(new[]{"available","configured","source","status"})&&!stateJson.Contains(testSecret),"OneBot token state exposes only four safe fields");
        }
        check(fallback.Read()==testSecret&&fallback.State() is {Configured:true,Source:"environment"},"OneBot environment token remains a fallback");
        var invalidFallback=new QqCredential(directory,()=>"invalid token");
        try{invalidFallback.Read();check(false,"OneBot invalid environment token must fail closed");}
        catch(QqCredentialException){check(true,"OneBot invalid environment token fails closed");}
        if(!OperatingSystem.IsWindows()){
            check(!credential.State().Available&&!fallback.State().Available,"OneBot save is unavailable outside Windows while environment fallback works");
            try{credential.Save(testSecret);check(false,"OneBot save outside Windows must be rejected");}
            catch(QqCredentialException){check(true,"OneBot save outside Windows is rejected safely");}
            return;
        }
        try{
            credential.Clear();
            check(credential.Read() is null&&!credential.State().Configured,"OneBot absent saved credential is optional");
            credential.Save(testSecret);
            var restored=new QqCredential(directory,()=>"different-fallback");
            check(restored.Read()==testSecret&&restored.State() is {Available:true,Configured:true,Source:"credential-manager"},
                "OneBot saved credential survives a new instance and takes precedence over environment");
            try{credential.Save("private-marker\ninvalid");check(false,"OneBot invalid token must not overwrite saved value");}
            catch(ArgumentException e){check(!e.Message.Contains("private-marker")&&credential.Read()==testSecret,"OneBot invalid save preserves the old value and hides input in errors");}
            credential.Save(new string('~',2048));
            check(same.Read()==new string('~',2048),"OneBot maximum ASCII token fits the native credential blob");
            credential.Clear();credential.Clear();
            check(credential.Read() is null&&fallback.Read()==testSecret&&fallback.State().Source=="environment", "OneBot clear is idempotent and restores environment fallback");
        }finally{credential.Clear();}
    }
}
