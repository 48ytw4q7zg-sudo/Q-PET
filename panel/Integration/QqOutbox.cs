using System.Text.Json.Serialization;

namespace QPet.Integration;

internal sealed record OutboxResult(string Status, long? QqMessageId = null, string? Error = null);

// One task has exactly one final QQ delivery. Duplicate callbacks and uncertain
// send results keep the recorded state instead of blindly resending.
internal sealed class QqOutbox
{
    private readonly Dictionary<string, OutboxResult> results = new(StringComparer.Ordinal);
    private readonly object gate = new();

    internal OutboxResult Get(string taskId)
    {
        lock (gate) return results.TryGetValue(taskId, out var result) ? result : new("unknown");
    }

    internal OutboxResult Mark(string taskId, OutboxResult result)
    {
        if (string.IsNullOrWhiteSpace(taskId) || taskId.Length > 128) throw new InvalidDataException("协作任务标识无效。");
        lock (gate)
        {
            if (!results.TryGetValue(taskId, out var current)) results[taskId] = result;
            else if (current.Status is not ("sent" or "failed") && result.Status is "sent" or "failed") results[taskId] = result;
            return results[taskId];
        }
    }
}