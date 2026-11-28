using System.Text.Json;

namespace QPet;

internal sealed class Persona
{
    private sealed record Topic(string[] Match, string Gesture, string[] Lines);
    private sealed record Card(Dictionary<string,string[]> Events, Topic[] Topics);
    private readonly Card card;
    private readonly Dictionary<string,int> previous=new(StringComparer.Ordinal);

    internal Persona(string directory)
    {
        var path=Path.Combine(directory,"persona","q-pet.json");
        card=JsonSerializer.Deserialize<Card>(File.ReadAllBytes(path),new JsonSerializerOptions(JsonSerializerDefaults.Web))
            ?? throw new InvalidDataException("Q-PET 角色卡无法读取。");
    }

    private string Pick(string key,string[] options)
    {
        if(options.Length==1)return options[0];
        int index=previous.TryGetValue(key,out int last)
            ? (last+1+Random.Shared.Next(options.Length-1))%options.Length : Random.Shared.Next(options.Length);
        previous[key]=index;
        return options[index];
    }

    internal string Event(string name)=>Pick(name,card.Events[name]);
    internal (string Line,string Gesture) Reply(string input)
    {
        if(string.IsNullOrWhiteSpace(input)||input.Length>120)throw new ArgumentException("请输入 1 至 120 个字符。");
        var text=string.Concat(input.Where(c=>!char.IsWhiteSpace(c)));
        foreach(var topic in card.Topics)
            if(topic.Match.Any(word=>text.Contains(word,StringComparison.OrdinalIgnoreCase)))
                return (Pick(topic.Match[0],topic.Lines),topic.Gesture);
        return (Event("fallback"),"inspect");
    }
}
