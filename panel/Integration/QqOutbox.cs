using System.Text.Json;
using QPet.Social;

namespace QPet.Integration;

internal sealed record OutboxResult(string Status, long? QqMessageId = null, string? Error = null,
    IReadOnlyList<QqActionReceipt>? Receipts = null, int CompletedActions = 0, int TotalActions = 0)
{
    public QqActionReceipt[] FileReceipts => Receipts?.Where(r => r.Confirmed &&
        (r.Action is "upload_group_file" or "upload_private_file")).ToArray() ?? [];
}
internal sealed record CooperationTaskStatus(string Type, string TaskId, string Status, DateTimeOffset At, long? MessageId = null, string? Error = null,
    IReadOnlyList<QqActionReceipt>? Receipts = null, int CompletedActions = 0, int TotalActions = 0);

// Write-ahead persistence prevents callbacks and process restarts from
// replaying a send whose OneBot acknowledgement may have been lost.
internal sealed class QqOutbox
{
    private sealed record Entry(string Id, string Fingerprint, OutboxResult Result, DateTimeOffset At);
    private readonly Dictionary<string, Entry> entries = new(StringComparer.Ordinal);
    private readonly SemaphoreSlim deliveryGate = new(1, 1);
    private readonly object gate = new();
    private readonly string? file;
    internal QqOutbox(string? directory = null)
    {
        if (directory is null) return;
        Directory.CreateDirectory(directory);
        file = Path.Combine(directory, "cooperation-outbox.json");
        if (!File.Exists(file)) return;
        foreach (var entry in JsonSerializer.Deserialize<List<Entry>>(File.ReadAllText(file)) ?? [])
        {
            ValidateId(entry.Id);
            entries[entry.Id] = entry.Result.Status == "sending" ? entry with { Result = entry.Result with {
                Status = "uncertain", Error = "上次发送在确认回执前中断；已确认的发送回执已保留，不会自动重发。" } } : entry;
        }
    }
    internal OutboxResult Get(string deliveryId, string? fingerprint = null)
    {
        ValidateId(deliveryId);
        lock (gate)
        {
            if (!entries.TryGetValue(deliveryId, out var entry)) return new("unknown");
            if (fingerprint is not null && fingerprint != entry.Fingerprint)
                throw new InvalidDataException("同一投递标识不能用于不同消息。");
            return entry.Result;
        }
    }
    internal IReadOnlyList<CooperationTaskStatus> Recent
    {
        get { lock (gate) return entries.Values.OrderByDescending(x => x.At).Take(20).Select(x => new CooperationTaskStatus("delivery", x.Id, x.Result.Status, x.At, x.Result.QqMessageId, x.Result.Error,
            x.Result.Receipts, x.Result.CompletedActions, x.Result.TotalActions)).ToArray(); }
    }
    // Called only by the sender while this delivery holds deliveryGate. Each
    // actual action receipt is durable before the next platform action starts.
    internal void Progress(string id, OutboxResult progress)
    {
        lock (gate)
        {
            if (!entries.TryGetValue(id, out var current) || current.Result.Status != "sending" ||
                progress.Status != "sending" || progress.CompletedActions < current.Result.CompletedActions ||
                progress.CompletedActions > progress.TotalActions || progress.TotalActions is < 1 or > 64 ||
                current.Result.TotalActions > 0 && current.Result.TotalActions != progress.TotalActions ||
                (progress.Receipts?.Count ?? 0) != progress.CompletedActions ||
                progress.Receipts?.Any(receipt => !receipt.Confirmed) == true ||
                current.Result.Receipts is { } previous &&
                    !(progress.Receipts ?? []).Take(previous.Count).SequenceEqual(previous))
                throw new InvalidOperationException("发送进度无效。");
            entries[id] = current with { Result = progress };
            Save();
        }
    }
    private OutboxResult Interrupted(string id, string error)
    {
        lock (gate) return entries[id].Result with { Status = "uncertain", Error = error };
    }
    internal async Task<OutboxResult> DeliverAsync(string id, string fingerprint, Func<CancellationToken, Task<OutboxResult>> send, CancellationToken cancellationToken)
    {
        ValidateId(id);
        await deliveryGate.WaitAsync(cancellationToken);
        try
        {
            lock (gate)
            {
                if (entries.TryGetValue(id, out var previous))
                {
                    if (previous.Fingerprint != fingerprint) throw new InvalidDataException("同一投递标识不能用于不同消息。");
                    return previous.Result;
                }
                if (entries.Count >= 4096)
                {
                    var oldest = entries.Values.Where(x => x.Result.Status is "sent" or "failed").OrderBy(x => x.At).FirstOrDefault();
                    if (oldest is null) throw new InvalidDataException("协作发送队列包含过多未确认投递，请先核对发送回执。");
                    entries.Remove(oldest.Id);
                }
                entries[id] = new(id, fingerprint, new("sending"), DateTimeOffset.UtcNow);
                Save();
            }
            OutboxResult result;
            try
            {
                result = await send(cancellationToken);
                if (result.Status is not ("sent" or "failed" or "uncertain")) result = Interrupted(id, "发送器没有返回最终回执。");
            }
            catch (OperationCanceledException) { result = Interrupted(id, "等待发送回执时已取消；已确认回执已保留，不会自动重发。"); }
            catch (Exception e) when (e is IOException or HttpRequestException or InvalidOperationException)
            { result = Interrupted(id, "发送回执中断：" + e.GetType().Name); }
            lock (gate)
            {
                entries[id] = entries[id] with { Result = result };
                Save();
            }
            return result;
        }
        finally { deliveryGate.Release(); }
    }
    internal static void ValidateId(string id)
    {
        if (string.IsNullOrWhiteSpace(id) || id.Length > 256) throw new InvalidDataException("协作投递标识无效。");
    }
    private void Save()
    {
        if (file is null) return;
        File.WriteAllText(file + ".tmp", JsonSerializer.Serialize(entries.Values));
        File.Move(file + ".tmp", file, true);
    }
}
