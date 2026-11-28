using System.Buffers;
using System.Collections.Concurrent;
using System.Globalization;

namespace QPet.Core;

public sealed class CodexMonitor : IAsyncDisposable
{
    private const int SeedFileLimit = 64;
    private const int SliceLimit = 4 * 1024 * 1024;
    private readonly string root;
    private readonly CodexSessionTitles sessionTitles;
    private readonly TimeProvider time;
    private readonly CancellationTokenSource stop = new();
    private readonly ConcurrentDictionary<string, byte> pending = new(StringComparer.OrdinalIgnoreCase);
    private readonly Dictionary<string, RolloutTail> active = new(StringComparer.OrdinalIgnoreCase);
    private readonly Task task;
    private int needsRescan = 1;
    private bool seedLimited;
    private ActivitySnapshot current = ActivitySnapshot.Empty;
    private IReadOnlyList<AgentTaskRow> tasks = Array.Empty<AgentTaskRow>();

    public CodexMonitor(string root, TimeProvider? time = null)
    {
        this.root = Path.GetFullPath(root);
        sessionTitles=new(this.root);
        this.time = time ?? TimeProvider.System;
        task = Task.Run(WatchAsync);
    }

    public ActivitySnapshot Current => Volatile.Read(ref current);

    // Per-session task rows derived from the same incremental tails; no second Codex-wide scan.
    internal IReadOnlyList<AgentTaskRow> CurrentTasks => Volatile.Read(ref tasks);

    private async Task WatchAsync()
    {
        FileSystemWatcher? watcher = null;
        using var timer = new PeriodicTimer(TimeSpan.FromMilliseconds(700));
        DateTimeOffset lastScan = DateTimeOffset.MinValue;
        try
        {
            do
            {
                var now = time.GetUtcNow();
                bool available = Directory.Exists(root);
                if (watcher is null && available)
                {
                    watcher = StartWatcher();
                    Interlocked.Exchange(ref needsRescan, 1);
                }
                if (available && (Interlocked.Exchange(ref needsRescan, 0) != 0 ||
                    now - lastScan >= TimeSpan.FromSeconds(60)))
                {
                    DiscoverRecent(now);
                    lastScan = now;
                }
                foreach (var path in pending.Keys.Take(16))
                {
                    stop.Token.ThrowIfCancellationRequested();
                    if (!pending.TryRemove(path, out _))
                        continue;
                    if (!active.TryGetValue(path, out var tail))
                    {
                        if (active.Count >= 128)
                        {
                            var oldest = active.MinBy(pair => pair.Value.Session.LastSeen);
                            active.Remove(oldest.Key);
                            seedLimited = true;
                        }
                        tail = new(new SessionActivity());
                        active.Add(path, tail);
                    }
                    try
                    {
                        if (tail.Read(path, stop.Token))
                            Enqueue(path);
                    }
                    catch (FileNotFoundException)
                    {
                        active.Remove(path);
                    }
                    catch (DirectoryNotFoundException)
                    {
                        active.Remove(path);
                    }
                    catch (Exception ex) when (ex is IOException or UnauthorizedAccessException)
                    {
                        tail.Session.MarkPartial();
                    }
                }
                Volatile.Write(ref current, Describe(now, available, seedLimited || pending.Count != 0,
                    active.Values.Select(tail => tail.Session)));
                sessionTitles.Refresh(now);
                Volatile.Write(ref tasks, DescribeTasks(now, active));
            }
            while (await timer.WaitForNextTickAsync(stop.Token));
        }
        catch (OperationCanceledException) when (stop.IsCancellationRequested)
        {
        }
        finally
        {
            watcher?.Dispose();
        }
    }

    private FileSystemWatcher? StartWatcher()
    {
        FileSystemWatcher? watcher = null;
        try
        {
            watcher = new(root, "rollout-*.jsonl")
            {
                IncludeSubdirectories = true,
                NotifyFilter = NotifyFilters.FileName | NotifyFilters.LastWrite | NotifyFilters.Size,
            };
            watcher.Changed += (_, e) => Enqueue(e.FullPath);
            watcher.Created += (_, e) => Enqueue(e.FullPath);
            watcher.Renamed += (_, e) => { Enqueue(e.OldFullPath); Enqueue(e.FullPath); };
            watcher.Deleted += (_, e) => Enqueue(e.FullPath);
            watcher.Error += (_, _) => Interlocked.Exchange(ref needsRescan, 1);
            watcher.EnableRaisingEvents = true;
            return watcher;
        }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException or ArgumentException)
        {
            watcher?.Dispose();
            return null;
        }
    }

    private void Enqueue(string path)
    {
        if (Path.GetFileName(path).StartsWith("rollout-", StringComparison.OrdinalIgnoreCase) &&
            Path.GetExtension(path).Equals(".jsonl", StringComparison.OrdinalIgnoreCase))
            pending.TryAdd(path, 0);
    }

    private void DiscoverRecent(DateTimeOffset now)
    {
        try
        {
            var local = TimeZoneInfo.ConvertTime(now, time.LocalTimeZone);
            var latest = Enumerable.Range(-1, 3)
                .Select(diff => Path.Combine(root, local.AddDays(-diff).ToString("yyyy/MM/dd",
                    CultureInfo.InvariantCulture)))
                .Where(Directory.Exists)
                .SelectMany(directory => new DirectoryInfo(directory).EnumerateFiles("rollout-*.jsonl"))
                .OrderByDescending(file => file.LastWriteTimeUtc)
                .Take(SeedFileLimit + 1)
                .ToArray();
            seedLimited |= latest.Length > SeedFileLimit;
            foreach (var file in latest.Take(SeedFileLimit))
                Enqueue(file.FullName);
            foreach (var path in active.Keys)
                Enqueue(path);
        }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException)
        {
            seedLimited = true;
        }
    }

    internal static ActivitySnapshot Describe(DateTimeOffset now, bool available, bool partial,
        IEnumerable<SessionActivity> sessions)
    {
        var ranked = sessions.Select(session => (Session: session, Phase: session.Status(now)))
            .OrderByDescending(item => item.Phase switch
            {
                AgentPhase.Waiting => 4,
                AgentPhase.Working => 3,
                AgentPhase.Failed => 2,
                AgentPhase.Completed => 1,
                _ => 0,
            }).ThenByDescending(item => item.Session.LastWork).ToArray();
        if (ranked.Length == 0)
            return ActivitySnapshot.Empty with { SourceAvailable = available, Partial = partial };
        var top = ranked[0];
        var terminal = ranked.Select(item => item.Session).MaxBy(session => session.TerminalAt);
        var latestTurn = ranked.Select(item => item.Session).MaxBy(session => session.LastWork);
        var day = DateOnly.FromDateTime(now.LocalDateTime);
        long? tokens = null;
        foreach (var item in ranked)
        {
            if (item.Session.TokensOn(day) is { } sum)
            {
                long accumulated = tokens.GetValueOrDefault();
                tokens = sum > long.MaxValue - accumulated ? long.MaxValue : accumulated + sum;
            }
        }
        bool isActive = top.Phase is AgentPhase.Working or AgentPhase.Waiting;
        return new(top.Phase, isActive ? top.Session.Tool : null,
            isActive ? top.Session.ToolCount : 0, isActive && top.Session.LastToolFailed,
            ranked.Count(row => row.Phase is AgentPhase.Waiting or AgentPhase.Working),
            tokens, (isActive ? top.Session : latestTurn)?.TurnTokens,
            partial || ranked.Any(row => row.Session.Partial),
            ranked.Max(row => row.Session.LastSeen), terminal?.TerminalAt, terminal?.TerminalPhase, available);
    }

    public async ValueTask DisposeAsync()
    {
        await stop.CancelAsync();
        await task;
        stop.Dispose();
    }

    private const int TaskLimit = 64;

    private IReadOnlyList<AgentTaskRow> DescribeTasks(DateTimeOffset now, Dictionary<string, RolloutTail> active)
    {
        var rows = new List<AgentTaskRow>();
        foreach (var (path, tail) in active)
        {
            var session = tail.Session;
            var phase = session.Status(now);
            if (phase == AgentPhase.Idle)
                continue;
            rows.Add(new AgentTaskRow("codex:" + TaskText.PublicId(Path.GetFileName(path)), "codex",
                sessionTitles.Get(path)??session.TitleCandidate??TaskText.Generic,TaskText.PhaseOf(phase, session.Tool),
                session.Tool, session.LastSeen,session.Detail));
        }
        rows.Sort((a, b) =>
        {
            int order = TaskText.Priority(b.Phase).CompareTo(TaskText.Priority(a.Phase));
            return order != 0 ? order : b.UpdatedAt.CompareTo(a.UpdatedAt);
        });
        if (rows.Count > TaskLimit)
            rows.RemoveRange(TaskLimit, rows.Count - TaskLimit);
        return rows;
    }

    private sealed class RolloutTail(SessionActivity session)
    {
        private const int LineLimit = 512 * 1024;
        private const int HistoryLimit = 16 * 1024 * 1024;
        private long position;
        private bool discarding;
        public SessionActivity Session { get; private set; } = session;

        // Keep raw record bytes only for the duration of a read, never between app ticks.
        public bool Read(string path, CancellationToken cancellationToken)
        {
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
                Session = new();
            }
            if (file.Length - position > HistoryLimit)
            {
                position = file.Length - HistoryLimit;
                discarding = true;
                Session.MarkPartial();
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
                    cancellationToken.ThrowIfCancellationRequested();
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
                            {
                                discarding = true;
                                Session.MarkPartial();
                            }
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
                                Session.Ingest(record.AsMemory(0, end));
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
                return slice >= SliceLimit && position < file.Length;
            }
            finally
            {
                ArrayPool<byte>.Shared.Return(chunk, clearArray: true);
                ArrayPool<byte>.Shared.Return(record, clearArray: true);
            }
        }
    }
}
