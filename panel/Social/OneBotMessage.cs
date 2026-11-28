using System.Security.Cryptography;
using System.Text;
using System.Text.Json;

namespace QPet.Social;

// Parsed OneBot v11 message chain. Input is either the array form or the CQ string form.
// Escapes are decoded exactly once: string-form data/keys/text here, array-form never (already plain).
internal sealed class OneBotChain
{
    private readonly StringBuilder text=new();
    internal string Text=>text.ToString();
    internal string? Quote{get;private set;}
    internal bool Addressed{get;private set;}
    // A specific other account is @-ed; `at=all` is not a personal address and not counted.
    internal bool MentionsOther{get;private set;}

    internal OneBotChain(JsonElement message,string self)
    {
        if(message.ValueKind==JsonValueKind.Array){
            foreach(var seg in message.EnumerateArray()){
                if(seg.ValueKind!=JsonValueKind.Object)continue;
                Apply(Scalar(seg,"type"),seg.TryGetProperty("data",out var d)&&d.ValueKind==JsonValueKind.Object?d:default,self);
            }
        }else if(message.ValueKind==JsonValueKind.String&&message.GetString() is {Length:>0} raw)ParseString(raw,self);
    }

    private static string Scalar(JsonElement obj,string name)=>obj.ValueKind==JsonValueKind.Object&&obj.TryGetProperty(name,out var v)&&(v.ValueKind is JsonValueKind.String or JsonValueKind.Number)?v.ToString():"";

    private void Apply(string type,JsonElement data,string self)
    {
        switch(type){
            case "text":text.Append(Scalar(data,"text"));break;
            case "reply":Quote??=Scalar(data,"id");break;
            case "at":{
                string qq=Scalar(data,"qq");
                if(qq==self)Addressed=true;                    // only an exact match; extra attributes are ignored
                else if(qq is {Length:>0}&&qq!="all")MentionsOther=true;
                break;
            }
        }
    }

    private void ParseString(string raw,string self)
    {
        int i=0;
        while(i<raw.Length){
            int open=raw.IndexOf('[',i);
            if(open<0){text.Append(UnescapeText(raw[i..]));break;}
            text.Append(UnescapeText(raw[i..open]));
            // Not a code start: keep the literal bracket and rescan from the next character.
            if(open+4>raw.Length||string.CompareOrdinal(raw,open,"[CQ:",0,4)!=0){text.Append('[');i=open+1;continue;}
            int close=raw.IndexOf(']',open+4);
            if(close<0){text.Append('[');i=open+1;continue;}
            // A code body cannot contain a raw '[' (it is escaped); the inner one may be the real start.
            int inner=raw.IndexOf('[',open+4,close-open-4);
            if(inner>=0){text.Append('[');i=open+1;continue;}
            var parts=raw[(open+4)..close].Split(',');
            if(parts[0].Length is >0 and <=32){
                var data=new Dictionary<string,string>();
                for(int p=1;p<parts.Length;p++){
                    int eq=parts[p].IndexOf('=');
                    if(eq>0)data[UnescapeData(parts[p][..eq])]=UnescapeData(parts[p][(eq+1)..]);
                }
                Apply(parts[0],JsonSerializer.SerializeToElement(data),self);
            }else text.Append(raw[open..(close+1)]);
            i=close+1;
        }
    }

    // String-form data: ',', '[' and ']' are escaped. '&amp;' is decoded last, so "&amp;#91;" stays the literal text "&#91;".
    internal static string UnescapeData(string s)=>s.Replace("&#44;",",").Replace("&#91;","[").Replace("&#93;","]").Replace("&amp;","&");
    // Plain text outside codes never escapes ','.
    internal static string UnescapeText(string s)=>s.Replace("&#91;","[").Replace("&#93;","]").Replace("&amp;","&");
}
