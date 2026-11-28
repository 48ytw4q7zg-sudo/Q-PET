using System.Buffers;
using System.Collections.Concurrent;
using System.Text;
using System.Text.Json;
using System.Text.RegularExpressions;
using QPet.Social;

namespace QPet.Core;

/// <summary>
/// One row in the combined <c>snapshot.tasks</c> list. Frozen contract shared with the panel root,
/// which merges <see cref="CodexMonitor.CurrentTasks"/> and <see cref="AgentTaskMonitor.Current"/>.
/// Titles are local-only, sanitized, and never sent anywhere.
/// </summary>
internal sealed record AgentTaskRow(string Id, string Agent, string Title, string Phase, string? Tool, DateTimeOffset UpdatedAt,string? Detail=null);

/// <summary>
/// Local, offline-safe helpers shared by the Codex and agent task rows: short titles that never
/// carry credentials, file paths, tool arguments/results or metadata; tool and agent slugs; and the
/// phase vocabulary the panel front-end already understands.
/// </summary>
internal static class TaskText
{
    public const string Generic = "本地任务";
    private const int MaxTitle = 240;
    private const int MaxCandidate = 2000;

    private static readonly Regex DrivePath = new(@"[A-Za-z]:[\\/]", RegexOptions.Compiled, TimeSpan.FromSeconds(1));
    private static readonly Regex HomePath = new(@"~[\\/]", RegexOptions.Compiled, TimeSpan.FromSeconds(1));
    private static readonly Regex UncPath = new(@"\\\\[A-Za-z0-9_.$-]", RegexOptions.Compiled, TimeSpan.FromSeconds(1));
    private static readonly Regex RootPath = new(@"(?:^|[\s'""(`])/(?:home|Users|root|var|etc|tmp|mnt|opt|data|proc|sys|usr|lib|workspace|projects|repos)/", RegexOptions.Compiled, TimeSpan.FromSeconds(1));

    private static readonly HashSet<string> Phases = new(StringComparer.Ordinal)
    {
        "started", "thinking", "running", "responding", "waiting", "pending", "queued",
        "completed", "failed", "cancelled", "canceled", "working",
    };

    /// <summary>
    /// Produces a short, safe title from an explicit name or an opening prompt. The full candidate is
    /// inspected for credentials and paths before its first line is taken; risky or oversized input
    /// collapses to a generic title. Tool arguments, tool results and other metadata are never used.
    /// </summary>
    public static string SafeTitle(string? raw)
    {
        if (string.IsNullOrWhiteSpace(raw))
            return Generic;
        var full = raw.Trim();
        if (full.Length == 0)
            return Generic;
        if (full.Length > MaxCandidate || CompanionMemory.Sanitize(full) != full || ContainsPath(full))
            return Generic;
        var line = FirstLine(full);
        if (line.Length == 0 || CompanionMemory.Sanitize(line) != line || ContainsPath(line))
            return Generic;
        var collapsed = Collapse(line);
        if (collapsed.Length == 0)
            return Generic;
        return collapsed.Length > MaxTitle ? collapsed[..MaxTitle] : collapsed;
    }

    public static string? SafeTool(string? raw)
    {
        if (raw is null)
            return null;
        var last = raw[(raw.LastIndexOf('.') + 1)..];
        return last.Length is > 0 and <= 48 && CompanionMemory.Sanitize(last)==last && last.All(ch => char.IsAsciiLetterOrDigit(ch) || ch is '_' or '-') ? last : null;
    }

    public static string SafeAgent(string? raw)
    {
        if (string.IsNullOrWhiteSpace(raw))
            return "local";
        var cleaned = new string(raw.Trim().Where(ch => char.IsAsciiLetterOrDigit(ch) || ch is '_' or '-').ToArray());
        return cleaned.Length is > 0 and <= 24 && CompanionMemory.Sanitize(cleaned)==cleaned ? cleaned : "local";
    }
    internal static string PublicId(string id)=>id.Length<=128 && CompanionMemory.Sanitize(id)==id &&
        id.All(c=>char.IsAsciiLetterOrDigit(c)||c is '.' or '_' or '-')?id:
        Convert.ToHexString(System.Security.Cryptography.SHA256.HashData(Encoding.UTF8.GetBytes(id)))[..20];

    public static string NormalizePhase(string? raw)
    {
        var phase = (raw ?? string.Empty).Trim().ToLowerInvariant();
        return Phases.Contains(phase) ? phase : "running";
    }

    public static string PhaseOf(AgentPhase phase, string? tool) => phase switch
    {
        AgentPhase.Working => tool is null ? "thinking" : "running",
        AgentPhase.Waiting => "waiting",
        AgentPhase.Completed => "completed",
        AgentPhase.Failed => "failed",
        _ => "thinking",
    };

    public static int Priority(string phase) => phase switch
    {
        "waiting" => 5,
        "running" => 4,
        "thinking" or "responding" => 3,
        "started" => 2,
        "pending" or "queued" => 1,
        _ => 0,
    };

    private static bool ContainsPath(string text) =>
        DrivePath.IsMatch(text) || HomePath.IsMatch(text) || UncPath.IsMatch(text) || RootPath.IsMatch(text) ||
        text.Split('\n').Any(line => line.TrimStart().StartsWith('/'));

    private static string FirstLine(string text)
    {
        var cut = text.IndexOfAny(new[] { '\n', '\r' });
        return (cut < 0 ? text : text[..cut]).Trim();
    }

    private static string Collapse(string text)
    {
        var builder = new StringBuilder(text.Length);
        bool pendingSpace = false;
        foreach (var ch in text)
        {
            if (char.IsControl(ch))
                continue;
            if (char.IsWhiteSpace(ch))
            {
                pendingSpace = builder.Length > 0;
                continue;
            }
            if (pendingSpace)
            {
                builder.Append(' ');
                pendingSpace = false;
            }
            builder.Append(ch);
        }
        return builder.ToString();
    }
}

/// <summary>
/// Watches three local roots for live agent tasks and exposes a bounded, recency-filtered snapshot.
/// pi and Claude Code sessions each live in one JSONL file; the extra activity feed carries explicit
/// per-session records. Reading is incremental (batched bytes, partial lines, truncation and rename
/// handled); no file is fully rescanned on a UI poll. Nothing leaves the machine.
/// </summary>
internal sealed class AgentTaskMonitor : IAsyncDisposable
{
    private const int SeedFileLimit = 64;
    private const int PendingBatch = 24;
    private const int MaxTails = 128;
    private const int MaxStates = 256;
    private const int MaxTasks = 64;
    private static readonly TimeSpan TickInterval = TimeSpan.FromMilliseconds(500);
    private static readonly TimeSpan DiscoveryInterval = TimeSpan.FromSeconds(30);
    private static readonly TimeSpan ActiveWindow = TimeSpan.FromMinutes(30);
    private static readonly TimeSpan TerminalWindow = TimeSpan.FromSeconds(90);
    private static readonly JsonDocumentOptions JsonOpts = new() { MaxDepth = 64 };

    private readonly string? piRoot;
    private readonly string? claudeRoot;
    private readonly string? feedRoot;
    private readonly TimeProvider time = TimeProvider.System;
    private readonly CancellationTokenSource stop = new();
    private readonly ConcurrentDictionary<string, byte> pending = new(StringComparer.OrdinalIgnoreCase);
    private readonly Dictionary<string, FileTail> tails = new(StringComparer.OrdinalIgnoreCase);
    private readonly Dictionary<string, TaskState> states = new(StringComparer.OrdinalIgnoreCase);
    private readonly Dictionary<string, FileSystemWatcher> watchers = new(StringComparer.OrdinalIgnoreCase);
    private readonly Task task;
    private int needsDiscovery = 1;
    private IReadOnlyList<AgentTaskRow> current = Array.Empty<AgentTaskRow>();

    public AgentTaskMonitor(string piRoot, string claudeRoot, string feedRoot)
    {
        this.piRoot = NormalizeRoot(piRoot);
        this.claudeRoot = NormalizeRoot(claudeRoot);
        this.feedRoot = NormalizeRoot(feedRoot);
        task = Task.Run(WatchAsync);
    }

    public IReadOnlyList<AgentTaskRow> Current => Volatile.Read(ref current);

    private async Task WatchAsync()
    {
        using var timer = new PeriodicTimer(TickInterval);
        DateTimeOffset lastDiscovery = DateTimeOffset.MinValue;
        try
        {
            do
            {
                var now = time.GetUtcNow();
                EnsureWatchers();
                if (Interlocked.Exchange(ref needsDiscovery, 0) != 0 || now - lastDiscovery >= DiscoveryInterval)
                {
                    Discover(now);
                    lastDiscovery = now;
                }
                foreach (var path in pending.Keys.Take(PendingBatch).ToArray())
                {
                    stop.Token.ThrowIfCancellationRequested();
                    if (!pending.TryRemove(path, out _))
                        continue;
                    ProcessFile(path, now);
                }
                EvictStates(now);
                Volatile.Write(ref current, Snapshot(now));
            }
            while (await timer.WaitForNextTickAsync(stop.Token));
        }
        catch (OperationCanceledException) when (stop.IsCancellationRequested)
        {
        }
        finally
        {
            foreach (var watcher in watchers.Values)
            {
                try { watcher.Dispose(); } catch (ObjectDisposedException) { }
                catch (IOException) { }
                catch (UnauthorizedAccessException) { }
            }
        }
    }

    private void EnsureWatchers()
    {
        foreach (var root in watchers.Keys.ToArray())
        {
            if (!Directory.Exists(root) && watchers.Remove(root, out var stale))
            {
                try { stale.Dispose(); } catch (IOException) { }
            }
        }
        foreach (var root in RootPaths())
        {
            if (root is null || watchers.ContainsKey(root) || !Directory.Exists(root))
                continue;
            try
            {
                var watcher = new FileSystemWatcher(root, "*.jsonl")
                {
                    IncludeSubdirectories = true,
                    NotifyFilter = NotifyFilters.FileName | NotifyFilters.LastWrite | NotifyFilters.Size,
                };
                watcher.Changed += (_, e) => Enqueue(e.FullPath);
                watcher.Created += (_, e) => Enqueue(e.FullPath);
                watcher.Renamed += (_, e) => { Enqueue(e.OldFullPath); Enqueue(e.FullPath); };
                watcher.Deleted += (_, e) => Enqueue(e.FullPath);
                watcher.Error += (_, _) => Interlocked.Exchange(ref needsDiscovery, 1);
                watcher.EnableRaisingEvents = true;
                watchers[root] = watcher;
            }
            catch (Exception ex) when (ex is IOException or UnauthorizedAccessException or ArgumentException)
            {
                // A root that cannot be watched is still covered by bounded periodic discovery.
            }
        }
    }

    private IEnumerable<string?> RootPaths()
    {
        yield return piRoot;
        yield return claudeRoot;
        yield return feedRoot;
    }

    private string? SourceOf(string full)
    {
        if (piRoot is not null && full.StartsWith(piRoot, StringComparison.OrdinalIgnoreCase))
            return "pi";
        if (claudeRoot is not null && full.StartsWith(claudeRoot, StringComparison.OrdinalIgnoreCase))
            return "claude";
        if (feedRoot is not null && full.StartsWith(feedRoot, StringComparison.OrdinalIgnoreCase))
            return "feed";
        return null;
    }

    private void Enqueue(string? path)
    {
        if (string.IsNullOrEmpty(path) || !path.EndsWith(".jsonl", StringComparison.OrdinalIgnoreCase))
            return;
        try { pending.TryAdd(Path.GetFullPath(path), 0); }
        catch (Exception ex) when (ex is IOException or ArgumentException or NotSupportedException) { }
    }

    private void Discover(DateTimeOffset now)
    {
        foreach (var root in RootPaths())
        {
            if (root is null)
                continue;
            try
            {
                if (!Directory.Exists(root))
                    continue;
                var files = new DirectoryInfo(root).EnumerateFiles("*.jsonl",new EnumerationOptions{RecurseSubdirectories=true,
                    IgnoreInaccessible=true,AttributesToSkip=FileAttributes.ReparsePoint})
                    .OrderByDescending(file => file.LastWriteTimeUtc)
                    .Take(SeedFileLimit + 1);
                foreach (var file in files.Take(SeedFileLimit))
                    Enqueue(file.FullName);
            }
            catch (Exception ex) when (ex is IOException or UnauthorizedAccessException)
            {
                // Discovery is best-effort; the next interval or a watcher event retries.
            }
        }
        // Re-enqueue live tails so a missed notification is caught without a full rescan.
        foreach (var path in tails.Keys)
            Enqueue(path);
    }

    private void ProcessFile(string path, DateTimeOffset now)
    {
        var source = SourceOf(path);
        if (source is null)
            return;
        if (!tails.TryGetValue(path, out var tail))
        {
            if (tails.Count >= MaxTails)
                EvictOldestTail();
            tail = new FileTail { Source = source };
            tails[path] = tail;
        }
        try
        {
            var more=tail.Read(path,
                () =>
                {
                    if (source is "pi" or "claude" && states.TryGetValue(path, out var reset))
                        reset.Reset();
                    else if(source=="feed")RemoveOwned(path);
                },
                line =>
                {
                    switch (source)
                    {
                        case "pi": IngestPi(path, line, now); break;
                        case "claude": IngestClaude(path, line, now); break;
                        default: IngestFeed(path,line, now); break;
                    }
                },
                now);
            if(more)Enqueue(path);
        }
        catch (FileNotFoundException) { tails.Remove(path); RemoveOwned(path); }
        catch (DirectoryNotFoundException) { tails.Remove(path); RemoveOwned(path); }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException)
        {
            // Transient share/IO contention: keep the tail and retry on the next change.
        }
    }

    private void EvictOldestTail()
    {
        var oldest = tails.MinBy(pair => pair.Value.LastRead);
        if (oldest.Key is not { } key)
            return;
        tails.Remove(key);
        RemoveOwned(key);
    }
    private void RemoveOwned(string path){
        states.Remove(path);
        foreach(var key in states.Where(pair=>string.Equals(pair.Value.FeedFile,path,StringComparison.OrdinalIgnoreCase)).Select(p=>p.Key).ToArray())states.Remove(key);
    }

    private void IngestPi(string path, ReadOnlyMemory<byte> line, DateTimeOffset now)
    {
        try
        {
            using var document = JsonDocument.Parse(line, JsonOpts);
            var root = document.RootElement;
            if (root.ValueKind != JsonValueKind.Object)
                return;
            var state = EnsureFileState(path, "pi");
            var stamp = Stamp(root);
            switch (Str(root, "type"))
            {
                case "session":
                    if (Key(root, "id", "sessionId", "session_id") is { } sid)
                        state.Id = "pi:" + sid;
                    state.Phase = "started";
                    break;
                case "session_info":
                    if (TaskPresentation.Title(Str(root, "name", "title")) is { } name)
                        state.ExplicitTitle = name;
                    break;
                case "message":
                    var message=Msg(root);
                    switch (Str(message, "role"))
                    {
                        case "user":
                            state.PromptTitle??=TaskPresentation.Title(ExtractText(message));
                            state.Phase = "thinking";
                            state.Tool = null;
                            state.Detail=null;
                            break;
                        case "assistant":
                            if (ExtractPiTool(message) is { } tool)
                            {
                                state.Phase = "running";
                                state.Tool = tool;
                                state.Detail=ToolCommand(message,tool);
                            }
                            else
                            {
                                state.Phase = Str(message,"stopReason") switch {"error" or "aborted"=>"failed","stop" or "endTurn"=>"completed",_=>"waiting"};
                                state.Tool = null;
                                state.EndCommand();
                            }
                            break;
                        case "toolResult":
                        case "tool_result":
                            state.Phase = Flag(message,"isError","is_error")?"failed":"thinking";
                            state.Tool = null;
                            state.EndCommand();
                            break;
                        default:return;
                    }
                    break;
                default:return;
            }
            state.Title = TaskText.SafeTitle(state.ExplicitTitle ?? state.PromptTitle);
            Touch(state, stamp, now);
        }
        catch (JsonException)
        {
            // A concurrent append or unsupported record cannot change the visible state.
        }
    }

    private void IngestClaude(string path, ReadOnlyMemory<byte> line, DateTimeOffset now)
    {
        try
        {
            using var document = JsonDocument.Parse(line, JsonOpts);
            var root = document.RootElement;
            if (root.ValueKind != JsonValueKind.Object)
                return;
            var state = EnsureFileState(path, "claude");
            var stamp = Stamp(root);
            if (Key(root, "sessionId", "session_id") is { } sid){
                var worker=Key(root,"agentId","agent_id");
                if(worker==null&&path.Contains(Path.DirectorySeparatorChar+"subagents"+Path.DirectorySeparatorChar,StringComparison.OrdinalIgnoreCase))
                    worker=TaskText.PublicId(Path.GetFileNameWithoutExtension(path));
                state.Id="claude:"+sid+(worker==null?"":":"+worker);
            }
            var type = Str(root, "type");
            switch (type)
            {
                case "user":
                    var userMessage = Msg(root);
                    if (HasToolResult(userMessage))
                    {
                        state.Phase = "thinking";
                        state.Tool = null;
                    }
                    else
                    {
                        state.PromptTitle??=TaskPresentation.Title(ExtractText(userMessage));
                        state.Phase = "thinking";
                        state.Tool = null;
                        state.Detail=null;
                    }
                    break;
                case "assistant":
                    if (ExtractClaudeTool(Msg(root)) is { } tool)
                    {
                        state.Phase = "running";
                        state.Tool = tool;
                        state.Detail=ToolCommand(Msg(root),tool);
                    }
                    else
                    {
                        state.Phase = "responding";
                        state.Tool = null;
                    }
                    break;
                case "result":
                    state.Phase = Flag(root, "is_error", "isError") ||
                        Str(root, "subtype") is "error" or "error_max_turns" or "error_during_execution"
                        ? "failed" : "completed";
                    state.Tool = null;
                    break;
                case "summary":
                    if (Str(root, "title", "summary") is { } summary)
                        state.ExplicitTitle = summary;
                    break;
                case "system":
                    if(Str(root,"subtype")=="turn_duration"){state.Phase="completed";state.Tool=null;}else return;
                    break;
                case "custom-title":
                    state.ExplicitTitle=TaskPresentation.Title(Str(root,"customTitle","title"))??state.ExplicitTitle;break;
                default:return;
            }
            if(state.Tool==null)state.EndCommand();
            if (type is "summary" or "system" or "result" && Str(root, "customTitle") is { } custom)
                state.ExplicitTitle = custom;
            state.Title = TaskPresentation.Title(state.ExplicitTitle)??state.PromptTitle??TaskText.Generic;
            Touch(state, stamp, now);
        }
        catch (JsonException)
        {
        }
    }

    private void IngestFeed(string path,ReadOnlyMemory<byte> line, DateTimeOffset now)
    {
        try
        {
            using var document = JsonDocument.Parse(line, JsonOpts);
            var root = document.RootElement;
            if (root.ValueKind != JsonValueKind.Object)
                return;
            if (Key(root, "sessionId", "session_id", "id") is not { } sessionId)
                return;
            var state = EnsureFeedState(sessionId);
            var stamp = Stamp(root);
            if(stamp!=null&&stamp<state.UpdatedAt)return;
            state.FeedFile=path;
            if (root.TryGetProperty("agent", out var agent) && agent.ValueKind == JsonValueKind.String)
                state.Agent = TaskText.SafeAgent(agent.GetString());
            if (root.TryGetProperty("title", out var title) && title.ValueKind == JsonValueKind.String)
            {
                state.ExplicitTitle = title.GetString();
                state.Title = TaskPresentation.Title(state.ExplicitTitle)??TaskText.Generic;
            }
            if (root.TryGetProperty("phase", out var phase) && phase.ValueKind == JsonValueKind.String)
                state.Phase = TaskText.NormalizePhase(phase.GetString());
            if (root.TryGetProperty("tool", out var tool))
                state.Tool = tool.ValueKind == JsonValueKind.String ? TaskText.SafeTool(tool.GetString()) : null;
            state.Detail=TaskPresentation.Command(Str(root,"command"))??(Str(root,"detail") is {} detail?TaskPresentation.Title(detail):null);
            Touch(state, stamp, now);
        }
        catch (JsonException)
        {
        }
    }

    private TaskState EnsureFileState(string path, string source)
    {
        if (states.TryGetValue(path, out var existing))
            return existing;
        var created = new TaskState
        {
            Id = source + ":" + TaskText.PublicId(Path.GetFileNameWithoutExtension(path)),
            Agent = source,
            Phase = "started",
            Title = TaskText.Generic,
        };
        states[path] = created;
        return created;
    }

    private TaskState EnsureFeedState(string sessionId)
    {
        var key = "feed:" + sessionId;
        if (states.TryGetValue(key, out var existing))
            return existing;
        var created = new TaskState
        {
            Id = key,
            Agent = "local",
            Phase = "running",
            Title = TaskText.Generic,
        };
        states[key] = created;
        return created;
    }

    private IReadOnlyList<AgentTaskRow> Snapshot(DateTimeOffset now)
    {
        var rows = new List<AgentTaskRow>(states.Count);
        foreach (var state in states.Values)
        {
            if (!Include(state, now, out var phase))
                continue;
            rows.Add(new AgentTaskRow(state.Id, state.Agent, state.Title, phase, state.Tool, state.UpdatedAt,state.Detail));
        }
        rows.Sort((a, b) =>
        {
            int order = TaskText.Priority(b.Phase).CompareTo(TaskText.Priority(a.Phase));
            return order != 0 ? order : b.UpdatedAt.CompareTo(a.UpdatedAt);
        });
        if (rows.Count > MaxTasks)
            rows.RemoveRange(MaxTasks, rows.Count - MaxTasks);
        return rows;
    }

    private static bool Include(TaskState state, DateTimeOffset now, out string phase)
    {
        phase = state.Phase;
        var age = now - state.UpdatedAt;
        return phase is "completed" or "failed" or "cancelled" or "canceled"
            ? age <= TerminalWindow
            : age <= ActiveWindow;
    }

    private void EvictStates(DateTimeOffset now)
    {
        if (states.Count <= MaxStates)
            return;
        var excess = states.Count - MaxStates;
        foreach (var stale in states.Where(pair => !Include(pair.Value, now, out _))
                     .OrderBy(pair => pair.Value.UpdatedAt).Take(excess).Select(pair => pair.Key).ToArray())
        {
            states.Remove(stale);
            excess--;
        }
        if (excess <= 0)
            return;
        foreach (var pair in states.OrderBy(pair => pair.Value.UpdatedAt).Take(excess).ToArray())
            states.Remove(pair.Key);
    }

    private void Touch(TaskState state, DateTimeOffset? stamp, DateTimeOffset now)
    {
        var at = stamp?.ToUniversalTime() ?? now;
        if (at > state.UpdatedAt)
            state.UpdatedAt = at;
    }

    public async ValueTask DisposeAsync()
    {
        await stop.CancelAsync();
        await task;
        stop.Dispose();
    }

    private static string? NormalizeRoot(string? root)
    {
        if (string.IsNullOrWhiteSpace(root))
            return null;
        try
        {
            var full = Path.GetFullPath(root.Trim());
            return full.EndsWith(Path.DirectorySeparatorChar) || full.EndsWith(Path.AltDirectorySeparatorChar)
                ? full
                : full + Path.DirectorySeparatorChar;
        }
        catch (Exception ex) when (ex is IOException or ArgumentException or NotSupportedException)
        {
            return null;
        }
    }

    private static JsonElement Msg(JsonElement root) =>
        root.TryGetProperty("message", out var message) && message.ValueKind == JsonValueKind.Object ? message : root;

    private static string? ExtractText(JsonElement node)
    {
        if (node.TryGetProperty("text", out var direct) && direct.ValueKind == JsonValueKind.String)
            return direct.GetString();
        if (!node.TryGetProperty("content", out var content))
            return null;
        if (content.ValueKind == JsonValueKind.String)
            return content.GetString();
        if (content.ValueKind != JsonValueKind.Array)
            return null;
        var builder = new StringBuilder();
        foreach (var block in content.EnumerateArray())
        {
            if (block.ValueKind != JsonValueKind.Object)
                continue;
            if (Str(block, "type") is "text" or "input_text" or "output_text" or null)
            {
                if (Str(block, "text") is { } text)
                {
                    if (builder.Length > 0)
                        builder.Append('\n');
                    builder.Append(text);
                }
            }
        }
        return builder.Length > 0 ? builder.ToString() : null;
    }

    private static string? ToolCommand(JsonElement message,string tool){
        if(tool.ToLowerInvariant() is not ("bash" or "shell" or "exec" or "exec_command" or "powershell" or "shell_command"))return null;
        static string? FromBlock(JsonElement b){
            if(b.ValueKind!=JsonValueKind.Object)return null;
            foreach(var field in new[]{"input","arguments","args"})if(b.TryGetProperty(field,out var args)&&args.ValueKind==JsonValueKind.Object)
                return TaskPresentation.Command(Str(args,"command","cmd"));
            return null;
        }
        if(message.TryGetProperty("toolCall",out var call)&&FromBlock(call) is {} result)return result;
        if(message.TryGetProperty("content",out var content)&&content.ValueKind==JsonValueKind.Array)
            foreach(var block in content.EnumerateArray())if(block.ValueKind==JsonValueKind.Object&&string.Equals(Str(block,"name"),tool,StringComparison.OrdinalIgnoreCase)&&FromBlock(block) is {} value)return value;
        return null;
    }
    private static string? ExtractPiTool(JsonElement root)
    {
        if (root.TryGetProperty("toolCall", out var call) && call.ValueKind == JsonValueKind.Object &&
            Str(call, "name", "tool", "toolName") is { } callName)
            return TaskText.SafeTool(callName);
        if (root.TryGetProperty("content", out var content) && content.ValueKind == JsonValueKind.Array)
        {
            foreach (var block in content.EnumerateArray())
            {
                if (block.ValueKind != JsonValueKind.Object)
                    continue;
                if (Str(block, "type") is "tool_use" or "toolCall" or "tool_call" or "function_call" &&
                    Str(block, "name", "tool", "toolName") is { } name)
                    return TaskText.SafeTool(name);
            }
        }
        return Str(root, "tool", "toolName") is { } direct ? TaskText.SafeTool(direct) : null;
    }

    private static string? ExtractClaudeTool(JsonElement message)
    {
        if (!message.TryGetProperty("content", out var content) || content.ValueKind != JsonValueKind.Array)
            return null;
        foreach (var block in content.EnumerateArray())
        {
            if (block.ValueKind == JsonValueKind.Object && Str(block, "type") == "tool_use" &&
                Str(block, "name") is { } name)
                return TaskText.SafeTool(name);
        }
        return null;
    }

    private static bool HasToolResult(JsonElement message)
    {
        if (!message.TryGetProperty("content", out var content) || content.ValueKind != JsonValueKind.Array)
            return false;
        foreach (var block in content.EnumerateArray())
            if (block.ValueKind == JsonValueKind.Object && Str(block, "type") == "tool_result")
                return true;
        return false;
    }

    private static string? Str(JsonElement node, params string[] names)
    {
        foreach (var name in names)
            if (node.TryGetProperty(name, out var value) && value.ValueKind == JsonValueKind.String)
                return value.GetString();
        return null;
    }

    private static string? Key(JsonElement node, params string[] names)
    {
        foreach (var name in names)
            if (node.TryGetProperty(name, out var value) && value.ValueKind == JsonValueKind.String &&
                value.GetString() is { Length: > 0 and <= 160 } text)
                return TaskText.PublicId(text);
        return null;
    }

    private static bool Flag(JsonElement node, params string[] names)
    {
        foreach (var name in names)
            if (node.TryGetProperty(name, out var value) && value.ValueKind == JsonValueKind.True)
                return true;
        return false;
    }

    private static DateTimeOffset? Stamp(JsonElement node)
    {
        foreach (var name in new[] { "timestamp", "time", "createdAt", "created_at", "updatedAt" })
            if (node.TryGetProperty(name, out var value) && value.ValueKind == JsonValueKind.String &&
                value.TryGetDateTimeOffset(out var parsed))
                return parsed;
        foreach (var name in new[] { "timestamp", "time", "ts" })
            if (node.TryGetProperty(name, out var value) && value.ValueKind == JsonValueKind.Number &&
                value.TryGetInt64(out var seconds))
                return DateTimeOffset.FromUnixTimeSeconds(seconds);
        return null;
    }

    private sealed class TaskState
    {
        public string Id = "";
        public string Agent = "local";
        public string Title = TaskText.Generic;
        public string? Detail,FeedFile;
        public void EndCommand(){if(Detail?.StartsWith("正在运行",StringComparison.Ordinal)==true)Detail="已运行"+Detail[4..];}
        public string Phase = "started";
        public string? Tool;
        public DateTimeOffset UpdatedAt;
        public string? ExplicitTitle;
        public string? PromptTitle;

        public void Reset()
        {
            Phase = "started";
            Tool = null;
            ExplicitTitle = null;
            PromptTitle = null;
            Title = TaskText.Generic;
            Detail=null;
            UpdatedAt = default;
        }
    }

    private sealed class FileTail
    {
        private const int LineLimit = 256 * 1024;
        private const int SliceLimit = 2 * 1024 * 1024;
        private const long HistoryLimit = 8 * 1024 * 1024;
        private long position;
        private bool discarding;
        public string Source = "";
        public DateTimeOffset LastRead;

        // Reads only new bytes; keeps a partial line across reads; resets on truncation; keeps raw
        // record bytes only for the duration of the synchronous callback.
        public bool Read(string path, Action onTruncate, Action<ReadOnlyMemory<byte>> onLine, DateTimeOffset now)
        {
            LastRead = now;
            if ((File.GetAttributes(path) & FileAttributes.ReparsePoint) != 0)
                return false;
            using var file = new FileStream(path, FileMode.Open, FileAccess.Read,
                FileShare.ReadWrite | FileShare.Delete, 65536, FileOptions.SequentialScan);
            if (file.Length == position)
                return false;
            if (file.Length < position)
            {
                position = 0;
                discarding = false;
                onTruncate();
            }
            if (file.Length - position > HistoryLimit)
            {
                position = file.Length - HistoryLimit;
                discarding = true;
            }
            file.Position = position;
            var chunk = ArrayPool<byte>.Shared.Rent(65536);
            var record = ArrayPool<byte>.Shared.Rent(LineLimit);
            try
            {
                int recordSize = 0;
                int slice = 0;
                int count;
                while (slice < SliceLimit && (count = file.Read(chunk, 0, 65536)) != 0)
                {
                    long chunkStart = file.Position - count;
                    slice += count;
                    int index = 0;
                    while (index < count)
                    {
                        var remaining = chunk.AsSpan(index, count - index);
                        int newline = remaining.IndexOf((byte)'\n');
                        int partSize = newline < 0 ? remaining.Length : newline;
                        if (!discarding)
                        {
                            if (recordSize + partSize > LineLimit)
                                discarding = true;
                            else
                            {
                                remaining[..partSize].CopyTo(record.AsSpan(recordSize));
                                recordSize += partSize;
                            }
                        }
                        index += partSize;
                        if (newline >= 0)
                        {
                            int end = recordSize;
                            if (end > 0 && record[end - 1] == (byte)'\r')
                                end--;
                            if (!discarding && end > 0)
                                onLine(record.AsMemory(0, end));
                            index++;
                            position = chunkStart + index;
                            discarding = false;
                            recordSize = 0;
                        }
                        else if (discarding)
                        {
                            position = chunkStart + index;
                        }
                    }
                }
            }
            finally
            {
                ArrayPool<byte>.Shared.Return(chunk, clearArray: true);
                ArrayPool<byte>.Shared.Return(record, clearArray: true);
            }
            return file.Position<file.Length;
        }
    }
}
