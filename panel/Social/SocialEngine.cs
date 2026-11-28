using System.Collections.Concurrent;
using System.Globalization;
using System.Text.Json;

namespace QPet.Social;

internal sealed record SocialSettings
{
    public bool QqEnabled {get;init;}
    public string Gateway {get;init;}="ws://127.0.0.1:6700/";
    public string OwnerQq {get;init;}="";
    public string[] Groups {get;init;}=[];
    public bool ModelEnabled {get;init;}
    public string AgentBackend {get;init;}="proxy";
    public string ModelId {get;init;}="";
    public bool ProactiveEnabled {get;init;}
    public string Channel {get;init;}="desktop";
    public int IdleMinutes {get;init;}=45;
    public string From {get;init;}="09:00";
    public string Until {get;init;}="21:30";
    public int CooldownMinutes {get;init;}=180;
}
internal sealed record PetBubble(string Id,string Text,DateTimeOffset At);

internal sealed class SocialEngine : IAsyncDisposable
{
    internal const string Owner="owner";
    private static readonly JsonSerializerOptions Json=new(JsonSerializerDefaults.Web){WriteIndented=true};
    private readonly string root;
    private readonly object meta=new();
    private readonly ConcurrentDictionary<string,SemaphoreSlim> queues=new(StringComparer.Ordinal);
    private readonly Persona persona=new(AppContext.BaseDirectory);
    private readonly CompanionMemory memory;
    private readonly LocalModel models;
    private readonly QqBridge qq;
    private volatile SocialSettings config;
    private volatile string modelStatus="就绪";
    private volatile string lastRoute="";
    private long ownerChanges;
    private sealed record Delivery(Dictionary<string,List<string>> Sent,PetBubble? LastBubble,DateTimeOffset? LastProactive,Dictionary<string,DateTimeOffset> OpenRound);
    private Delivery delivery;
    internal bool RequiresResidency=>config.QqEnabled || config.ProactiveEnabled;
    internal SocialSettings Settings=>config;

    internal SocialEngine(string directory)
    {
        root=Path.Combine(directory,"social");Directory.CreateDirectory(root);
        memory=new(root);models=new(root);
        var catalog=models.Describe();
        config=Load("settings.json",new SocialSettings{ModelEnabled=catalog.Available,ModelId=catalog.DefaultModel});
        Validate(config,catalog,loading:true);
        delivery=Load("delivery.json",new Delivery(new(),null,null,new()));
        qq=new(()=>config,(m,ct)=>DecideAsync(m,false,ct,fromQq:true),WasSelf,RememberSent);
    }

    private T Load<T>(string name,T fallback)
    {
        var file=Path.Combine(root,name);
        if(!File.Exists(file))return fallback;
        return JsonSerializer.Deserialize<T>(File.ReadAllBytes(file),Json)??throw new InvalidDataException("社交配置无法读取，请核对本机存档。");
    }
    private void Save<T>(string name,T value)
    {
        var destination=Path.Combine(root,name);var tmp=destination+"."+Guid.NewGuid().ToString("N")+".tmp";
        try{File.WriteAllBytes(tmp,JsonSerializer.SerializeToUtf8Bytes(value,Json));File.Move(tmp,destination,true);}finally{File.Delete(tmp);}
    }
    private static void Validate(SocialSettings c,ModelCatalog catalog,bool loading=false)
    {
        if(c.AgentBackend is not ("proxy" or "pi" or "codex"))throw new ArgumentException("请选择有效的本机 Agent。");
        if(!QqBridge.ValidEndpoint(c.Gateway)||c.Groups is null||c.Groups.Length>32||c.Groups.Any(g=>!QqBridge.AccountId(g))||
            c.OwnerQq is null||c.OwnerQq.Length>0&&!QqBridge.AccountId(c.OwnerQq)||c.QqEnabled&&c.OwnerQq.Length==0&&c.Groups.Length==0)
            throw new ArgumentException("请使用本机 OneBot WebSocket，并指定授权群或本人 QQ。");
        if(!loading&&c.ModelEnabled&&(!catalog.Available||!catalog.Models.Contains(c.ModelId,StringComparer.Ordinal)))throw new ArgumentException("请选择本机已绑定的模型。");
        if(c.Channel is not ("desktop" or "qq")||c.IdleMinutes is <1 or >1440||c.CooldownMinutes is <1 or >10080 || !TryClock(c.From,out _)||!TryClock(c.Until,out _))throw new ArgumentException("主动搭话的载体、时段或间隔无效。");
        if(c.ProactiveEnabled&&c.Channel=="qq"&&(!c.QqEnabled||!QqBridge.AccountId(c.OwnerQq)))throw new ArgumentException("QQ 主动搭话需要启用网关并填写本人 QQ。");
    }
    private static bool TryClock(string? s,out TimeOnly t)=>TimeOnly.TryParseExact(s,"HH:mm",CultureInfo.InvariantCulture,DateTimeStyles.None,out t);
    internal SocialSettings Configure(JsonElement json)
    {
        if(json.ValueKind!=JsonValueKind.Object)throw new ArgumentException("需要设置对象。");
        lock(meta){
            var original=config;var combined=JsonSerializer.SerializeToNode(config,Json)!.AsObject();
            foreach(var prop in json.EnumerateObject()){
                if(!combined.ContainsKey(prop.Name))throw new ArgumentException("未知设置。");
                combined[prop.Name]=System.Text.Json.Nodes.JsonNode.Parse(prop.Value.GetRawText());
            }
            var next=combined.Deserialize<SocialSettings>(Json)??throw new ArgumentException("设置无效。");
            Validate(next,models.Describe());next=next with{Groups=next.Groups.Distinct(StringComparer.Ordinal).ToArray()};
            Save("settings.json",next);config=next;
            if(next.QqEnabled!=original.QqEnabled||next.Gateway!=original.Gateway||next.OwnerQq!=original.OwnerQq||!next.Groups.SequenceEqual(original.Groups))qq.Reconnect();
            return next;
        }
    }
    private bool WasSelf(string scope,string id){lock(meta)return delivery.Sent.TryGetValue(scope,out var ids)&&ids.Contains(id,StringComparer.Ordinal);}
    private void RememberSent(string scope,string id,string text)
    {
        memory.Record(scope,id,"Q-PET",text,true,DateTimeOffset.UtcNow,true);
        lock(meta){if(!delivery.Sent.TryGetValue(scope,out var ids))delivery.Sent[scope]=ids=[];if(ids.Contains(id))return;
            ids.Add(id);if(ids.Count>100)ids.RemoveAt(0);Save("delivery.json",delivery);}
    }
    internal object State(string scope=Owner)
    {
        scope=AllowedScope(scope);
        var m=memory.Snapshot(scope,DateTimeOffset.UtcNow);var catalog=models.Describe();
        lock(meta)return new{settings=config,scopes=new[]{Owner,"simulation"}.Concat(config.Groups.Select(g=>"qq-group:"+g)),scope,model=new{catalog.Available,catalog.Models,catalog.Protocol,catalog.DefaultModel,status=modelStatus},gatewayStatus=qq.Status,
            agent=new{available=AgentTurn.Available(),lastRoute,status=modelStatus},startup=LoginStartup.State(),
            memory=new{m.Card,m.ResumeCue,m.Intents},lastBubble=delivery.LastBubble,archiveCount=(int?)null};
    }
    internal PetBubble? Bubble(){lock(meta)return delivery.LastBubble;}
    internal Task<(int Count,ModelCatalog Catalog)> RefreshModelsAsync(CancellationToken ct)=>models.RefreshDirectoryAsync(ct);
    private string AllowedScope(string? scope)=>scope is null or "" or "owner"?Owner:scope=="simulation"||config.Groups.Any(g=>scope=="qq-group:"+g)?scope:throw new ArgumentException("请选择当前授权的记忆范围。");
    internal bool Forget(string id,string? scope=null)
    {
        var actual=AllowedScope(scope);
        bool removed=memory.Forget(actual,id,DateTimeOffset.UtcNow);
        if(removed&&actual==Owner)Interlocked.Increment(ref ownerChanges);
        return removed;
    }
    internal async Task<SocialPlan> TalkAsync(string input,CancellationToken ct)
    {
        if(string.IsNullOrWhiteSpace(input)||input.Length>120)throw new ArgumentException("请输入 1 至 120 个字符。");
        return await DecideAsync(new(Owner,Guid.NewGuid().ToString("N"),"你",input,true,true,false,false,null,DateTimeOffset.UtcNow),false,ct);
    }
    internal Task<SocialPlan> SimulateAsync(string text,bool addressed,bool quoteOther,CancellationToken ct)=>
        DecideAsync(new("simulation","sim-"+Guid.NewGuid().ToString("N"),"模拟群友",text,false,addressed,false,quoteOther,quoteOther?"another":null,DateTimeOffset.UtcNow),true,ct);

    private async Task<SocialPlan> DecideAsync(Incoming incoming,bool forceOffline,CancellationToken ct,bool fromQq=false)
    {
        var queue=queues.GetOrAdd(incoming.Scope,_=>new(1,1));await queue.WaitAsync(ct);
        try{
            var now=DateTimeOffset.UtcNow;var before=memory.Snapshot(incoming.Scope,now);
            var clean=CompanionMemory.Sanitize(incoming.Text);var m=incoming with{Text=clean};
            var named=m.Addressed||m.ReplyToSelf||m.Text.Contains("小鲸鱼",StringComparison.Ordinal)||m.Text.Contains("Q-PET",StringComparison.OrdinalIgnoreCase)||m.Text.Contains("D指导",StringComparison.OrdinalIgnoreCase)||m.Text.Contains("DeepSeek",StringComparison.OrdinalIgnoreCase);
            bool ongoing;lock(meta)ongoing=delivery.OpenRound.TryGetValue(m.Scope,out var until)&&until>=now;
            bool groupTopic=m.Text.Contains("有人知道",StringComparison.Ordinal)||m.Text.Contains("谁也",StringComparison.Ordinal)||m.Text.Contains("想弄明白",StringComparison.Ordinal);
            bool watch=m.Direct||named||(!m.QuotesOther && (ongoing||groupTopic));
            if(clean.Length==0||clean=="[敏感内容已省略]")watch=false;
            bool forgetRequest=watch && (m.Direct || m.Speaker==config.OwnerQq) && (clean.StartsWith("忘掉",StringComparison.Ordinal)||clean.StartsWith("忘记",StringComparison.Ordinal));
            if(memory.HasEvent(m.Scope,m.Id))return new(false,[],true,null,"idle","silent");
            if(m.Scope==Owner)Interlocked.Increment(ref ownerChanges);
            if(!watch || forgetRequest)memory.Record(m.Scope,m.Id,m.Speaker,m.Text,false,m.At,false);
            if(!watch)return new(false,[],true,null,"idle","silent");
            if(forgetRequest){var part=clean[2..].Trim(' ', '：',':','，');var hit=part.Length>0?before.Card.FirstOrDefault(n=>n.Text.Contains(part,StringComparison.OrdinalIgnoreCase)):null;
                bool forgotten=hit is not null && memory.Forget(m.Scope,hit.Id,now);var line=forgotten?"从近期卡划掉了":"近期卡里没找到";
                if(!fromQq)memory.Record(m.Scope,"out:"+m.Id+":0","Q-PET",line,true,now,true);
                return new(true,[new(line)],true,null,"inspect","offline");}
            SocialPlan? result=null;
            try{
                var current=config;
                if(!forceOffline&&current.ModelEnabled){var response=await models.DecideAsync(m,before,current.ModelId,384,ct,current.AgentBackend);result=response.Plan;modelStatus=response.Status;}
                else if(!forceOffline)modelStatus="本地角色规则已处理本轮。";
                if(result is null)result=LocalReply(m,before,named,ongoing,groupTopic);
                else if((m.Direct||named)&&result.Lines.Count==0){
                    modelStatus="所选 Agent 保持了沉默，本句由本地角色回应。";
                    result=LocalReply(m,before,named,ongoing,groupTopic);
                }
            }finally{
                memory.Record(m.Scope,m.Id,m.Speaker,m.Text,false,m.At,result?.Watched==true);
            }
            if(!forceOffline)lastRoute=result.Route=="model"?"proxy":result.Route;
            if(!result.Watched)return new(false,[],true,null,"idle",result.Route);
            if(fromQq && !m.Direct && m.ReplyToSelf && result.Lines.Count>0 && result.Lines[0].ReplyTo is null)
                result=result with {Lines=[result.Lines[0] with {ReplyTo=m.Id},..result.Lines.Skip(1)]};
            if(result.EndRound)memory.SetCue(m.Scope,result.NextCue,now);
            lock(meta){if(result.EndRound)delivery.OpenRound.Remove(m.Scope);else delivery.OpenRound[m.Scope]=now.AddMinutes(3);Save("delivery.json",delivery);}
            if(!fromQq)for(int i=0;i<result.Lines.Count;i++)memory.Record(m.Scope,"out:"+m.Id+":"+i,"Q-PET",result.Lines[i].Text,true,now,true);
            return result;
        }finally{queue.Release();}
    }

    private SocialPlan LocalReply(Incoming m,MemorySnapshot memoryCard,bool named,bool ongoing,bool groupTopic)
    {
        if(!m.Direct&&!named&&!ongoing&&!groupTopic)return new(true,[],true,null,"idle","offline");
        if(!m.Direct&&!named&&ongoing&&m.Text.Trim() is "嗯" or "好" or "哈哈" or "收到")return new(true,[],true,"等对方下次接着说","idle","offline");
        if(m.Text.Contains("先到这")||m.Text.Contains("回头聊")||m.Text.Contains("明天再聊"))return new(true,[new("行，回头接着聊")],true,"接着问："+Clip(m.Text,48),"doze","offline");
        if(m.Text.Contains("上次聊")&&memoryCard.ResumeCue is {Length:>0} cue)return new(true,[new(Clip(cue,70))],false,cue,"inspect","offline");
        if((m.Text.Contains("记得")||m.Text.Contains("我喜欢什么")||m.Text.Contains("我叫什么"))&&memoryCard.Card.FirstOrDefault() is { } note)return new(true,[new(Clip(note.Text,72))],false,null,"inspect","offline");
        if(m.Text.Contains("记住"))return new(true,[new("记进小本了")],true,"下次接这件事", "inspect","offline");
        if(m.Text.Contains("说两句"))return new(true,[new("我在"),new("你接着说")],false,null,"stretch","offline");
        if(groupTopic&&!named&&!m.Direct)return new(true,[new("这题我也好奇")],false,"等群友补充线索","inspect","offline");
        (string line,string gesture) reply;lock(persona)reply=persona.Reply(Clip(m.Text,120));
        return new(true,[new(reply.line)],true,"下次听听后续",reply.gesture,"offline");
    }
    private static string Clip(string text,int limit)=>text[..Math.Min(text.Length,limit)];

    private static string IntentionText(MemoryIntent i)=>i.Kind=="ask" ? "上回说的「"+Clip(i.Text,42)+"」，后来弄明白了吗？" : "刚想起「"+Clip(i.Text,42)+"」，要一起接着做吗？";
    internal object Preview(){var i=memory.Snapshot(Owner,DateTimeOffset.UtcNow).Intents.FirstOrDefault();return i is null ? new{text="还没有近期想继续的事。",kind="none"} : new{text=IntentionText(i),kind=i.Kind};}
    private static bool InProactiveWindow(SocialSettings c,DateTimeOffset now)
    {
        var local=TimeOnly.FromDateTime(now.LocalDateTime);TryClock(c.From,out var start);TryClock(c.Until,out var end);
        return start==end||(start<end?local>=start&&local<end:local>=start||local<end);
    }
    internal async Task TickAsync(DateTimeOffset now,CancellationToken ct)
    {
        var c=config;if(!c.ProactiveEnabled || c.Channel=="qq"&&!qq.Ready)return;
        if(!InProactiveWindow(c,now))return;
        lock(meta)if(delivery.LastProactive is { } prior&&now-prior<TimeSpan.FromMinutes(c.CooldownMinutes))return;
        var ownerRevision=Interlocked.Read(ref ownerChanges);
        var card=memory.Snapshot(Owner,now);var intent=card.Intents.FirstOrDefault();
        if(intent is null||card.LastInteraction is not { } activity||now-activity<TimeSpan.FromMinutes(c.IdleMinutes))return;
        // Reserve before calling a model or sending anything, including after a restart.
        if(!memory.MarkIntentUsed(Owner,intent.Id,now))return;
        string text=IntentionText(intent);
        if(c.ModelEnabled){
            var prompt=new Incoming(Owner,"intent-"+intent.Id,"Q-PET",intent.Text,true,false,false,false,null,now);
            var answer=await models.DecideAsync(prompt,card,c.ModelId,192,ct,c.AgentBackend,proactive:true);
            modelStatus=answer.Status;
            if(answer.Plan is { } plan){
                lastRoute=plan.Route=="model"?"proxy":plan.Route;
                if(!plan.Watched||plan.Lines.Count==0)return;
                text=plan.Lines[0].Text;
            }else lastRoute="offline";
        }
        if(config!=c || ownerRevision!=Interlocked.Read(ref ownerChanges) || !InProactiveWindow(c,DateTimeOffset.UtcNow) || c.Channel=="qq"&&!qq.Ready)return;
        var bubble=new PetBubble(Guid.NewGuid().ToString("N"),text,now);
        lock(meta){delivery=delivery with{LastProactive=now,LastBubble=c.Channel=="desktop"?bubble:delivery.LastBubble};Save("delivery.json",delivery);}
        if(c.Channel=="qq"){await qq.SendLineAsync(Owner,new(text),ct);return;}
        memory.Record(Owner,"proactive:"+bubble.Id,"Q-PET",text,true,now,true);
    }
    public async ValueTask DisposeAsync(){await qq.DisposeAsync();models.Dispose();foreach(var gate in queues.Values)gate.Dispose();}
}
