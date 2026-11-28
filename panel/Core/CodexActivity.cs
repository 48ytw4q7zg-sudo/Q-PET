using System.Text.Json;

namespace QPet.Core;

public enum AgentPhase { Idle, Working, Waiting, Completed, Failed }

public sealed record ActivitySnapshot(AgentPhase Phase, string? Tool, int ActiveTools,
    bool ToolFailed, int ActiveSessions, long? TodayTokens, long? TurnTokens, bool Partial,
    DateTimeOffset? LastSeen, DateTimeOffset? TerminalAt, AgentPhase? TerminalPhase, bool SourceAvailable)
{
    public static ActivitySnapshot Empty { get; } =
        new(AgentPhase.Idle, null, 0, false, 0, null, null, false, null, null, null, false);
}

internal sealed class SessionActivity
{
    private readonly Dictionary<string, string> tools = new(StringComparer.Ordinal);
    private readonly HashSet<string> waits = new(StringComparer.Ordinal);
    private readonly HashSet<string> pendingQuestions = new(StringComparer.Ordinal);
    private readonly Dictionary<DateOnly, long> usage = [];
    private long? cumulative;
    private string? turnId;
    private bool turnBoundarySeen;
    private string? titleCandidate;
    public DateTimeOffset LastSeen { get; private set; }
    public DateTimeOffset LastWork { get; private set; }
    public DateTimeOffset? TerminalAt { get; private set; }
    public AgentPhase? TerminalPhase { get; private set; }
    public bool LastToolFailed { get; private set; }
    public long? TurnTokens { get; private set; }
    public string? Tool => tools.Count == 0 ? null : tools.Last().Value;
    public int ToolCount => tools.Count;
    public bool Partial { get; private set; }
    // Raw first user prompt; the panel sanitizes it into a short, safe title. Never tool args/results.
    public string? TitleCandidate => titleCandidate;
    internal string? Detail {get;private set;}
    private string? detailCall;
    private bool inTurn;

    public AgentPhase Status(DateTimeOffset now)
    {
        if (now - LastWork <= TimeSpan.FromMinutes(60))
        {
            if (waits.Count != 0)
                return AgentPhase.Waiting;
            if (inTurn)
                return AgentPhase.Working;
        }
        if (TerminalAt is { } end && now - end < TimeSpan.FromSeconds(25))
            return TerminalPhase ?? AgentPhase.Idle;
        return AgentPhase.Idle;
    }

    public long? TokensOn(DateOnly date) => usage.TryGetValue(date, out var total) ? total : null;
    public void MarkPartial() => Partial = true;

    public void Ingest(ReadOnlyMemory<byte> line)
    {
        try
        {
            using var document = JsonDocument.Parse(line, new JsonDocumentOptions { MaxDepth = 64 });
            var item = document.RootElement;
            if (item.ValueKind != JsonValueKind.Object ||
                !item.TryGetProperty("timestamp", out var stamp) || stamp.ValueKind != JsonValueKind.String ||
                !stamp.TryGetDateTimeOffset(out var timestamp) ||
                !item.TryGetProperty("payload", out var payload) || payload.ValueKind != JsonValueKind.Object)
                return;
            var type = String(item, "type");
            if (type is "session_meta")
            {
                if (timestamp > LastSeen)
                    LastSeen = timestamp;
                return;
            }
            if (type is not ("event_msg" or "response_item"))
                return;

            string? variant = String(payload, "type");
            if (type == "response_item")
                ApplyResponse(variant, payload, timestamp);
            else
                ApplyEvent(variant, payload, timestamp);
        }
        catch (JsonException)
        {
            // A concurrent append or an unsupported record cannot change the visible state.
        }
    }

    private void ApplyResponse(string? type, JsonElement payload, DateTimeOffset at)
    {
        string? id = Key(payload, "call_id", "id");
        if (type is "function_call" or "custom_tool_call" && id is not null)
        {
            string? name = SafeToolName(String(payload, "name"));
            StartTool(id, name, at);
            SetCommand(id,TaskPresentation.CodexCommand(payload,String(payload,"name")));
            if (name == "request_user_input_async") pendingQuestions.Add(id);
            if (name is "request_user_input" or "request_user_input_async" or "request_permissions")
                waits.Add(id);
        }
        else if (type is "function_call_output" or "custom_tool_call_output" && id is not null)
        {
            if (IsTrue(payload, "isError") || IsTrue(payload, "is_error") || IsFalse(payload, "success"))
            { LastToolFailed = true; pendingQuestions.Remove(id); }
            EndTool(id, at);
        }
        else if (type is "message" && String(payload, "role") == "user" && titleCandidate is null &&
            UserText(payload) is { } prompt)
        {
            titleCandidate = TaskPresentation.Title(prompt);
        }
    }

    // Extracts the user's own prompt text (never tool arguments or results) for a local task title.
    private static string? UserText(JsonElement node)
    {
        if (String(node, "message") is { } message)
            return message;
        if (String(node, "text") is { } text)
            return text;
        if (!node.TryGetProperty("content", out var content))
            return null;
        if (content.ValueKind == JsonValueKind.String)
            return content.GetString();
        if (content.ValueKind != JsonValueKind.Array)
            return null;
        var parts = new List<string>();
        foreach (var block in content.EnumerateArray())
            if (block.ValueKind == JsonValueKind.Object &&
                String(block, "type") is "input_text" or "output_text" or "text" &&
                String(block, "text") is { } piece)
                parts.Add(piece);
        return parts.Count > 0 ? string.Join('\n', parts) : null;
    }

    private void ApplyEvent(string? type, JsonElement payload, DateTimeOffset at)
    {
        string? id;
        switch (type)
        {
            case "task_started":
            case "turn_started":
                StartTurn(Key(payload, "turn_id"), at, explicitBoundary: true);
                break;
            case "user_message":
                if (pendingQuestions.Count > 0)
                {
                    waits.ExceptWith(pendingQuestions);
                    pendingQuestions.Clear();
                    Touch(at);
                }
                if (!inTurn)
                    StartTurn(null, at, explicitBoundary: true);
                if (titleCandidate is null && UserText(payload) is { } prompt)
                    titleCandidate = TaskPresentation.Title(prompt);
                break;
            case "exec_command_begin":
            case "mcp_tool_call_begin":
            case "dynamic_tool_call_request":
                id = Key(payload, "call_id", "item_id");
                if (id is not null){
                    StartTool(id, SafeToolName(String(payload, "tool_name") ?? String(payload, "tool")) ??
                        (type == "exec_command_begin" ? "exec_command" : "tool"), at);
                    SetCommand(id,TaskPresentation.CodexCommand(payload,type=="exec_command_begin"?"exec_command":String(payload,"tool_name")));
                }
                break;
            case "exec_approval_request":
            case "apply_patch_approval_request":
            case "request_permissions":
            case "request_user_input":
            case "elicitation_request":
                id = Key(payload, "call_id", "id", "item_id", "request_id") ?? "approval";
                waits.Add(id);
                Touch(at);
                inTurn = true;
                break;
            case "approval_resolved":
            case "network_approval_resolved":
            case "elicitation_abandoned":
                id = Key(payload, "call_id", "id", "item_id", "request_id") ?? "approval";
                if (waits.Remove(id))
                    Touch(at);
                break;
            case "exec_command_end":
            case "mcp_tool_call_end":
            case "dynamic_tool_call_response":
                id = Key(payload, "call_id", "item_id");
                LastToolFailed = Number(payload, "exit_code") is { } exit && exit != 0 ||
                    IsFalse(payload, "success");
                if (id is not null)
                    EndTool(id, at);
                else
                    Touch(at);
                break;
            case "item_completed":
                if (payload.TryGetProperty("item", out var item) && item.ValueKind == JsonValueKind.Object)
                    CompleteItem(item, at);
                break;
            case "task_complete":
            case "turn_complete":
            case "turn_completed":
                id = Key(payload, "turn_id");
                if (MatchesTurn(id))
                    Finish(TerminalPhase == AgentPhase.Failed && !inTurn ? AgentPhase.Failed : AgentPhase.Completed, at);
                break;
            case "turn_aborted":
            case "task_failed":
            case "turn_failed":
                if (MatchesTurn(Key(payload, "turn_id")))
                    Finish(AgentPhase.Failed, at);
                break;
            case "error":
                if (!IsTrue(payload, "will_retry") && !IsTrue(payload, "recoverable"))
                    Finish(AgentPhase.Failed, at);
                break;
            case "token_count":
                RecordTokens(payload, at);
                break;
        }
    }

    private void CompleteItem(JsonElement item, DateTimeOffset at)
    {
        var type = String(item, "type");
        var info = item;
        // Rollout item variants can be flat or carry the data under the type's name.
        if (type is null)
        {
            foreach (string candidate in new[] { "CommandExecution", "McpToolCall", "FileChange", "DynamicToolCall" })
            {
                if (!item.TryGetProperty(candidate, out var nested) || nested.ValueKind != JsonValueKind.Object)
                    continue;
                type = candidate;
                info = nested;
                break;
            }
        }
        if (type is not ("CommandExecution" or "McpToolCall" or "FileChange" or "DynamicToolCall"
            or "command_execution" or "mcp_tool_call" or "file_change" or "dynamic_tool_call"))
            return;
        LastToolFailed = Number(info, "exitCode") is { } exit && exit != 0 ||
            String(info, "status") is "failed" or "declined" || IsFalse(info, "success");
        if (Key(info, "call_id", "id", "item_id") is { } id)
            EndTool(id, at);
        else if (inTurn)
            Touch(at);
    }

    private void RecordTokens(JsonElement payload, DateTimeOffset timestamp)
    {
        if (!payload.TryGetProperty("info", out var info) || info.ValueKind != JsonValueKind.Object)
            return;
        long? total = NestedCount(info, "total_token_usage");
        long? last = NestedCount(info, "last_token_usage");
        long? increment = total is { } sum && cumulative is { } previous && sum >= previous
            ? sum - previous
            : last;
        if (total is not null)
            cumulative = total;
        if (increment is not { } amount || amount < 0)
            return;
        var day = DateOnly.FromDateTime(timestamp.LocalDateTime);
        usage[day] = AddSaturated(usage.GetValueOrDefault(day), amount);
        if (inTurn && turnBoundarySeen)
            TurnTokens = AddSaturated(TurnTokens.GetValueOrDefault(), amount);
        if (inTurn)
            Touch(timestamp);
        else if (timestamp > LastSeen)
            LastSeen = timestamp;
    }

    private void StartTurn(string? id, DateTimeOffset at, bool explicitBoundary)
    {
        if (id is not null && id == turnId && inTurn)
            return;
        turnId = id;
        turnBoundarySeen = explicitBoundary;
        inTurn = true;
        TurnTokens = null;
        LastToolFailed = false;
        tools.Clear();
        Detail=null;detailCall=null;
        waits.Clear();
        pendingQuestions.Clear();
        Touch(at);
    }

    private bool MatchesTurn(string? id) => turnId is null || id is null || id == turnId;

    private void StartTool(string id, string? name, DateTimeOffset at)
    {
        if (!inTurn)
            StartTurn(null, at, explicitBoundary: false);
        tools[id] = name ?? "tool";
        LastToolFailed = false;
        Touch(at);
    }

    private void EndTool(string id, DateTimeOffset at)
    {
        if(id==detailCall)FinishCommand();
        bool removedTool = tools.Remove(id);
        bool removedWait = !pendingQuestions.Contains(id) && waits.Remove(id);
        if (removedTool || removedWait || inTurn)
            Touch(at);
    }

    private void Finish(AgentPhase phase, DateTimeOffset at)
    {
        FinishCommand();
        inTurn = false;
        tools.Clear();
        waits.Clear();
        pendingQuestions.Clear();
        TerminalAt = at;
        TerminalPhase = phase;
        Touch(at);
    }

    private void SetCommand(string id,string? command){
        if(command!=null){detailCall=id;Detail=command;}
        else if(detailCall!=id){detailCall=null;Detail=null;}
    }
    private void FinishCommand(){
        if(Detail?.StartsWith("正在运行",StringComparison.Ordinal)==true)Detail="已运行"+Detail[4..];
        detailCall=null;
    }

    private void Touch(DateTimeOffset at)
    {
        if (at > LastSeen)
            LastSeen = at;
        if (at > LastWork)
            LastWork = at;
    }

    private static long AddSaturated(long first, long next) => next > long.MaxValue - first ? long.MaxValue : first + next;

    private static long? NestedCount(JsonElement info, string property) =>
        info.TryGetProperty(property, out var item) && item.ValueKind == JsonValueKind.Object
            ? Number(item, "total_tokens") is >= 0 and var count ? count : null
            : null;

    private static long? Number(JsonElement element, string property) =>
        element.TryGetProperty(property, out var value) && value.ValueKind == JsonValueKind.Number &&
        value.TryGetInt64(out long number) ? number : null;

    private static bool IsTrue(JsonElement node, string key) =>
        node.TryGetProperty(key, out var value) && value.ValueKind == JsonValueKind.True;

    private static bool IsFalse(JsonElement node, string key) =>
        node.TryGetProperty(key, out var value) && value.ValueKind == JsonValueKind.False;

    private static string? String(JsonElement node, string property) =>
        node.TryGetProperty(property, out var value) && value.ValueKind == JsonValueKind.String
            ? value.GetString() : null;

    private static string? Key(JsonElement node, params string[] candidates)
    {
        foreach (var candidate in candidates)
        {
            if (String(node, candidate) is { Length: > 0 and <= 160 } value)
                return value;
        }
        return null;
    }

    private static string? SafeToolName(string? raw)
    {
        if (raw is null)
            return null;
        var last = raw[(raw.LastIndexOf('.') + 1)..];
        return last.Length is > 0 and <= 48 &&
            last.All(ch => char.IsAsciiLetterOrDigit(ch) || ch is '_' or '-') ? last : null;
    }
}
