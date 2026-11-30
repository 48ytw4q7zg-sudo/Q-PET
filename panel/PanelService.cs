using System.Globalization;
using System.Text.Json;
using QPet.Core;
using QPet.Social;

namespace QPet;

internal sealed class PanelService : IAsyncDisposable
{
    private readonly PetStore store;
    private readonly string sessions;
    private readonly string[] taskRoots;
    private readonly LocalVoice voice = new();
    private readonly Persona persona = new(AppContext.BaseDirectory);
    private readonly BillingClient proxy = new();
    private readonly SemaphoreSlim changes = new(1, 1);
    private PetData data;
    private CodexMonitor? monitor;
    private AgentTaskMonitor? otherAgents;
    private BillingSnapshot? bill;
    private string billStatus = "未连接";
    private DateTimeOffset lastFetch, announced = DateTimeOffset.UtcNow;
    private AgentPhase? lastPhase;
    private string phaseLine = "";
    internal readonly ModelLibrary Models;
    internal readonly SocialEngine Social;
    private static readonly HashSet<string> Gestures = ["doze","stretch","coffee","inspect","snack","blush","cube","surprise"];

    internal PanelService(string stateDirectory, string sessionDirectory, ModelLibrary models)
    {
        store = new(stateDirectory);
        data = store.Load();
        sessions = sessionDirectory;
        var home=Environment.GetFolderPath(Environment.SpecialFolder.UserProfile);
        var isolated=Environment.GetEnvironmentVariable("Q_PET_DATA_DIR") is not null;
        taskRoots=[
            Environment.GetEnvironmentVariable("Q_PET_PI_SESSIONS_DIR")??(isolated?Path.Combine(stateDirectory,"pi-sessions"):Path.Combine(home,".pi","agent","sessions")),
            Environment.GetEnvironmentVariable("Q_PET_CLAUDE_PROJECTS_DIR")??(isolated?Path.Combine(stateDirectory,"claude-projects"):Path.Combine(home,".claude","projects")),
            Environment.GetEnvironmentVariable("Q_PET_ACTIVITY_DIR")??Path.Combine(stateDirectory,"activity")];
        Models = models;
        Social = new SocialEngine(stateDirectory);
        if(data.Settings.WatchCodex){monitor=new(sessions);otherAgents=new(taskRoots[0],taskRoots[1],taskRoots[2]);}
    }

    internal async Task<object> ReadAsync(CancellationToken ct)
    {
        await changes.WaitAsync(ct);
        try { return View(); } finally { changes.Release(); }
    }

    private object View(string? feedback = null, string? gesture = null, IReadOnlyList<SocialLine>? conversationLines=null)
    {
        var s = data.Settings;
        var g = data.Growth;
        var a = monitor?.Current ?? ActivitySnapshot.Empty;
        var tasks=(monitor?.CurrentTasks??[]).Concat(otherAgents?.Current??[]).Concat(s.WatchCodex?Social.AgentTasks:[])
            .OrderByDescending(t=>TaskText.Priority(t.Phase)>0).ThenByDescending(t=>t.UpdatedAt).ToArray();
        if(tasks.FirstOrDefault() is {} top){
            var taskPhase=top.Phase switch{"waiting"=>AgentPhase.Waiting,"failed" or "cancelled"=>AgentPhase.Failed,
                "completed"=>AgentPhase.Completed,_=>AgentPhase.Working};
            if(a.Phase==AgentPhase.Idle||((a.Phase is AgentPhase.Failed or AgentPhase.Completed)&&(taskPhase is AgentPhase.Working or AgentPhase.Waiting)))
                a=a with{Phase=taskPhase,Tool=top.Tool,SourceAvailable=true};
        }
        if (a.Phase != lastPhase)
        {
            lastPhase = a.Phase;
            phaseLine = persona.Event(a.Phase.ToString().ToLowerInvariant());
        }
        var b = s.BalanceEnabled ? bill : null;
        var show = s.ShowAmounts;
        return new
        {
            tasks,
            activity = new
            {
                phase = a.Phase.ToString().ToLowerInvariant(),
                a.ActiveSessions,
                a.ActiveTools,
                a.Tool,
                a.ToolFailed,
                a.TodayTokens,
                a.TurnTokens,
                a.SourceAvailable,
                a.Partial
            },
            growth = new
            {
                g.Level,
                g.Experience,
                g.Pats,
                g.Feeds,
                g.CheckIns,
                g.Streak,
                g.BestStreak,
                diary = g.Diary.Select(x => new { x.At, action = x.Action.ToString().ToLowerInvariant(), x.Experience }),
                g.Achievements
            },
            settings = new
            {
                s.Theme,
                s.FollowPointer,
                s.ReducedMotion,
                s.IdleGestures,
                s.WatchCodex,
                s.VoiceEnabled,
                s.Volume,
                quietStart = s.QuietStart.ToString("HH:mm"),
                quietEnd = s.QuietEnd.ToString("HH:mm"),
                billingEnabled = s.BalanceEnabled,
                billingEndpoint = s.BalanceEndpoint,
                s.ShowAmounts,
                renderer = s.UseCubism ? "live2d" : "sprite"
            },
            billing = new
            {
                status = s.BalanceEnabled ? billStatus : "已关闭",
                currency = b?.Currency,
                balance = show ? b?.Balance : null,
                spentToday = show ? b?.SpentToday : null,
                lastTurnCost = show ? b?.LastTurnCost : null,
                lastTurnTokens = show ? b?.LastTurnTokens : null,
                mood = b?.Mood(s.LowBalance) ?? "",
                updatedAt = b?.UpdatedAt
            },
            live2dReady = Models.Package is not null,
            builtInModel = Models.BuiltIn,
            modelRevision = Models.Revision,
            notice = store.LoadNotice ?? (s.UseCubism ? Models.Notice : null),
            phaseLine,
            socialBubble=Social.Bubble(),
            socialAction=Social.Action(),
            feedback,
            conversationLines,
            gesture
        };
    }

    internal async Task<object> ActAsync(string action, CancellationToken ct)
    {
        await changes.WaitAsync(ct);
        try
        {
            var now = DateTimeOffset.Now;
            if (action is "refreshBilling" or "balance" or "daily" or "turn")
            {
                if (action=="refreshBilling" || bill is null || DateTimeOffset.UtcNow-lastFetch>TimeSpan.FromMinutes(2)) await FetchAsync(ct);
                var b = bill;
                if (b is null) return View(persona.Event("noBill"), "inspect");
                var reaction = b.Balance is null ? "inspect" : b.Balance <= data.Settings.LowBalance ? "surprise" : "blush";
                bool present=action switch {"daily"=>b.SpentToday.HasValue,"turn"=>b.LastTurnCost.HasValue||b.LastTurnTokens.HasValue,_=>b.Balance.HasValue};
                var cue=present ? action switch {"daily"=>"daily","turn"=>"turn",_=>b.Balance<=data.Settings.LowBalance?"balanceLow":"balanceOk"} : "noBill";
                var line=persona.Event(cue);
                if (data.Settings.AllowsSpeech(TimeOnly.FromDateTime(now.LocalDateTime))) await voice.SayAsync(line,data.Settings.Volume);
                if (!data.Settings.ShowAmounts) return View(line, reaction);
                var balance="余额 "+BillingClient.FormatMoney(b.Balance,b.Currency);
                var daily="今日 "+BillingClient.FormatMoney(b.SpentToday,b.Currency);
                var turn=$"本轮 {BillingClient.FormatMoney(b.LastTurnCost,b.Currency)} · {b.LastTurnTokens?.ToString("N0") ?? "—"} tokens";
                var metric=action switch {"balance"=>balance,"daily"=>daily,"turn"=>turn,_=>$"{balance} · {daily} · {turn}"};
                return View(line+"　"+metric,reaction);
            }
            if (action == "testVoice")
            {
                if (!data.Settings.AllowsSpeech(TimeOnly.FromDateTime(now.LocalDateTime))) return View("语音已静音，或当前处于安静时段。");
                var spoken = await voice.SayAsync(persona.Event("hello"), data.Settings.Volume);
                return View(spoken ? "已使用 Windows 本机音色。" : "Windows 本机音色不可用。");
            }
            if (action is "pat" or "feed" or "checkin")
            {
                var kind = action switch { "pat" => CareAction.Pat, "feed" => CareAction.Feed, _ => CareAction.CheckIn };
                var change = data.Growth.Apply(kind, now);
                if (change.Accepted) Save(data with { Growth = change.Growth });
                if (!change.Accepted) return View(change.Text, action == "pat" ? "pat" : null);
            }
            else if (!Gestures.Contains(action)) throw new ArgumentException("未知动作。");
            string interaction = persona.Event(action);
            if (data.Settings.AllowsSpeech(TimeOnly.FromDateTime(now.LocalDateTime))) await voice.SayAsync(interaction, data.Settings.Volume);
            return View(interaction, action);
        }
        finally { changes.Release(); }
    }

    internal async Task<object> TalkAsync(string input,CancellationToken ct,System.Text.Json.Nodes.JsonArray? attachments=null)
    {
        var plan=attachments is null?await Social.TalkAsync(input,ct):await Social.TalkMediaAsync(input,attachments,ct);
        await changes.WaitAsync(ct);
        try
        {
            var response=string.Join(" ",plan.Lines.Select(l=>l.Text));
            if(response.Length>0 && data.Settings.AllowsSpeech(TimeOnly.FromDateTime(DateTime.Now))) await voice.SayAsync(response,data.Settings.Volume);
            var pending=plan.Route.StartsWith("cooperation:",StringComparison.Ordinal)?"已交给 "+plan.Route[12..]+"，回复会显示在这里。":
                plan.Route=="cooperation-error"?"所选组件未接纳消息，请查看统一组件页的连接状态。":"这条不记。";
            return View(response.Length>0?response:pending,plan.Gesture,plan.Lines);
        }
        finally {changes.Release();}
    }

    internal async Task<object> ConfigureAsync(JsonElement patch, CancellationToken ct)
    {
        await changes.WaitAsync(ct);
        try
        {
            if (patch.ValueKind != JsonValueKind.Object) throw new ArgumentException("设置必须是 JSON 对象。");
            var before = data.Settings;
            var current = before;
            foreach (var field in patch.EnumerateObject())
            {
                var v = field.Value;
                current = field.Name switch
                {
                    "theme" => current with { Theme = Choice(v, "deep", "light") },
                    "renderer" => current with { UseCubism = Choice(v, "sprite", "live2d") == "live2d" },
                    "followPointer" => current with { FollowPointer = Boolean(v) },
                    "watchCodex" => current with { WatchCodex = Boolean(v) },
                    "reducedMotion" => current with { ReducedMotion = Boolean(v) },
                    "idleGestures" => current with { IdleGestures = Boolean(v) },
                    "voiceEnabled" => current with { VoiceEnabled = Boolean(v) },
                    "volume" when v.ValueKind == JsonValueKind.Number && v.TryGetInt32(out int n) && n is >= 0 and <= 100 => current with { Volume = n },
                    "quietStart" => current with { QuietStart = Time(v) },
                    "quietEnd" => current with { QuietEnd = Time(v) },
                    "billingEnabled" => current with { BalanceEnabled = Boolean(v) },
                    "showAmounts" => current with { ShowAmounts = Boolean(v) },
                    "billingEndpoint" when v.ValueKind == JsonValueKind.String && BillingClient.TryGetEndpoint(v.GetString(), out var ep) => current with { BalanceEndpoint = ep.AbsoluteUri },
                    _ => throw new ArgumentException("设置值无效；余额地址须为无查询参数的 127.0.0.1 或 [::1] 本机地址。")
                };
            }
            if (current.UseCubism && Models.Package is null) throw new ArgumentException(Models.Notice ?? "本机尚未配置 Cubism Core。");
            Save(data with { Settings = current });
            if (!current.AllowsSpeech(TimeOnly.FromDateTime(DateTime.Now))) await voice.SilenceAsync();
            if (before.WatchCodex != current.WatchCodex)
            {
                if (monitor is not null) await monitor.DisposeAsync();
                if (otherAgents is not null) await otherAgents.DisposeAsync();
                monitor = current.WatchCodex ? new(sessions) : null;
                otherAgents = current.WatchCodex ? new(taskRoots[0],taskRoots[1],taskRoots[2]) : null;
                announced = DateTimeOffset.UtcNow;
            }
            if (!current.BalanceEnabled || !before.BalanceEnabled || before.BalanceEndpoint != current.BalanceEndpoint)
            { bill = null; lastFetch = default; billStatus = current.BalanceEnabled ? "待查询" : "已关闭"; }
            return View("设置已保存在本机。");
        }
        finally { changes.Release(); }
    }

    private static string Choice(JsonElement v, string a, string b) => v.ValueKind == JsonValueKind.String && v.GetString() is string text && (text == a || text == b) ? text : throw new ArgumentException("未知选项。");
    private static bool Boolean(JsonElement v) => v.ValueKind is JsonValueKind.True or JsonValueKind.False ? v.GetBoolean() : throw new ArgumentException("开关值无效。");
    private static TimeOnly Time(JsonElement v) => v.ValueKind == JsonValueKind.String && TimeOnly.TryParseExact(v.GetString(), "HH:mm", CultureInfo.InvariantCulture, DateTimeStyles.None, out var t) ? t : throw new ArgumentException("请使用 24 小时时分。");
    private void Save(PetData next) { store.Save(next); data = next; }

    private async Task FetchAsync(CancellationToken ct)
    {
        if (!data.Settings.BalanceEnabled) { bill = null; billStatus = "余额代理已关闭。"; return; }
        lastFetch = DateTimeOffset.UtcNow;
        try { bill = await proxy.FetchAsync(data.Settings.BalanceEndpoint, ct); billStatus = "已连接本机代理"; }
        catch (Exception ex) when (ex is HttpRequestException or IOException or InvalidDataException or JsonException or OperationCanceledException or ArgumentException)
        {
            ct.ThrowIfCancellationRequested(); bill = null; billStatus = "本机代理未返回可用数据。";
        }
    }

    internal async Task TickAsync(CancellationToken ct)
    {
        await changes.WaitAsync(ct);
        try
        {
            var s = data.Settings; var a = monitor?.Current;
            if (a?.TerminalAt is DateTimeOffset at && at > announced)
            {
                announced = at;
                if (a.TerminalPhase == AgentPhase.Completed && s.AllowsSpeech(TimeOnly.FromDateTime(DateTime.Now)))
                    await voice.SayAsync(persona.Event("completed"), s.Volume);
            }
            if (s.BalanceEnabled && DateTimeOffset.UtcNow - lastFetch >= TimeSpan.FromMinutes(2)) await FetchAsync(ct);
        }
        finally { changes.Release(); }
    }

    public async ValueTask DisposeAsync() { await Social.DisposeAsync(); if (monitor is not null) await monitor.DisposeAsync(); if(otherAgents is not null)await otherAgents.DisposeAsync();voice.Dispose(); proxy.Dispose(); changes.Dispose(); }
}
