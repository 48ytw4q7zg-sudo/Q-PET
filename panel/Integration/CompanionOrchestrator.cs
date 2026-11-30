using System.Collections.Concurrent;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using System.Text.Json.Nodes;

namespace QPet.Integration;

internal sealed record CooperationIncoming(CooperationScope Scope, string MessageId, string SpeakerId, string DisplayName,
    string Text, JsonArray? Segments, bool Addressed, bool ReplyToSelf, bool QuotesOther, DateTimeOffset Timestamp);
internal sealed record CooperationRuntimeStatus(bool Enabled, string DialogueAgent, string ToolAgent, bool MaiBridgeReady, string Message);

// One ingress, independently acknowledged MaiBot callbacks, and one actual
// platform sender. Registering or generating a message is never a send receipt.
internal sealed class CompanionOrchestrator : IDisposable, IAsyncDisposable
{
    internal const string Protocol = "qpet-cooperation-v1";
    private sealed record IngressRecord(string Fingerprint, CooperationDispatch Result, DateTimeOffset At);
    private sealed record ToolRecord(string Fingerprint, AstrBotToolResult? Result, DateTimeOffset At);
    private readonly Func<CooperationOptions> options;
    private readonly Func<CooperationScope, JsonArray, CancellationToken, Task<OutboxResult>> send;
    private readonly Func<CooperationScope, object>? petState;
    private readonly Func<CooperationScope, string, bool>? petAction;
    private readonly ScopeRegistry scopes;
    private readonly QqOutbox outbox;
    private readonly HttpClient http;
    private readonly MaiBotBridgeClient mai;
    private readonly AstrBotAgentClient astr;
    private readonly ConcurrentDictionary<string, SemaphoreSlim> astrLanes = new(StringComparer.Ordinal);
    private readonly ConcurrentDictionary<string, Task<AstrBotToolResult>> runningTools = new(StringComparer.Ordinal);
    private readonly Dictionary<string, IngressRecord> ingress;
    private readonly Dictionary<string, ToolRecord> tools;
    private readonly object gate = new();
    private readonly string ingressFile;
    private readonly string toolsFile;
    private string notice = "协作引擎等待消息";
    private DateTimeOffset maiHeartbeat;
    internal event Action? Changed;
    internal CooperationOptions CurrentOptions => options();
    internal bool Enabled => options().Enabled;
    internal bool RequiresResidency => options().Enabled;
    internal string DialogueAgent => options().DialogueAgent;
    internal string Status => options().Error ?? notice;
    internal CooperationRuntimeStatus Snapshot
    {
        get
        {
            var current = options();
            return new(current.Enabled, current.DialogueAgent, current.ToolAgent,
                maiHeartbeat > DateTimeOffset.UtcNow.AddSeconds(-20), current.Error ?? notice);
        }
    }
    internal IReadOnlyList<CooperationTaskStatus> RecentTasks
    {
        get
        {
            lock (gate) return tools.Select(x => new CooperationTaskStatus("tool", x.Key, x.Value.Result is null ? "running-or-uncertain" : x.Value.Result.Ok ? "tool_completed" : "failed", x.Value.At, Error: x.Value.Result?.Error))
                .Concat(ingress.Select(x => new CooperationTaskStatus("ingress", x.Key, x.Value.Result.Status, x.Value.At, Error: x.Value.Result.Error)))
                .Concat(outbox.Recent).OrderByDescending(x => x.At).Take(40).ToArray();
        }
    }

    internal CompanionOrchestrator(string stateDirectory, Func<CooperationOptions> options,
        Func<CooperationScope, JsonArray, CancellationToken, Task<OutboxResult>> send,
        Func<CooperationScope, object>? petState = null, Func<CooperationScope, string, bool>? petAction = null)
    {
        Directory.CreateDirectory(stateDirectory);
        this.options = options;
        this.send = send;
        this.petState = petState;
        this.petAction = petAction;
        scopes = new(stateDirectory);
        outbox = new(stateDirectory);
        ingressFile = Path.Combine(stateDirectory, "cooperation-ingress.json");
        toolsFile = Path.Combine(stateDirectory, "cooperation-tools.json");
        ingress = ReadRecords<IngressRecord>(ingressFile);
        tools = ReadRecords<ToolRecord>(toolsFile);
        // The process may have stopped after remote acceptance but before the
        // local receipt was committed. Preserve uncertainty instead of replay.
        foreach (var (id, record) in ingress.ToArray())
            if (record.Result.Status == "dispatching") ingress[id] = record with { Result = new(false, "uncertain", "上次投递在确认前中断，不会自动重投。") };
        http = new(new SocketsHttpHandler { UseProxy = false, AllowAutoRedirect = false }) { Timeout = Timeout.InfiniteTimeSpan };
        mai = new(http);
        astr = new(http);
    }

    internal void MaiHandshake()
    {
        maiHeartbeat = DateTimeOffset.UtcNow;
        if (notice == "协作引擎等待消息") UpdateNotice("MaiBot 协作网关已连接");
    }

    internal async Task<CooperationDispatch> SubmitAsync(CooperationIncoming incoming, CancellationToken cancellationToken)
        => await SubmitCoreAsync(incoming, "message", cancellationToken);

    internal async Task<CooperationDispatch> SubmitProactiveAsync(CooperationScope scope, string intent, CancellationToken cancellationToken)
        => await SubmitCoreAsync(new(scope, "proactive-" + Guid.NewGuid().ToString("N"), scope.Kind == "desktop" ? "desktop" : scope.Id,
            "Q-PET", intent, null, false, false, false, DateTimeOffset.UtcNow), "proactive", cancellationToken);

    private async Task<CooperationDispatch> SubmitCoreAsync(CooperationIncoming incoming, string type, CancellationToken cancellationToken)
    {
        var current = options();
        if (!current.Enabled || current.DialogueAgent == "qpet") return new(false, "local", current.Error);
        if (!current.Allows(incoming.Scope)) return new(false, "forbidden", "此聊天范围未获协作授权。");
        if (string.IsNullOrWhiteSpace(incoming.MessageId) || incoming.MessageId.Length > 256 || incoming.Text.Length > 32000 || (incoming.Segments?.Count ?? 0) > 128)
            return new(false, "invalid", "协作消息超出允许范围。");
        if (!current.VisionEnabled && incoming.Segments?.Any(s => s?["type"]?.ToString() is "image" or "video") == true)
            return new(false, "disabled", "视觉能力已在统一设置关闭，未投递此媒体消息。");
        if (!current.SttEnabled && incoming.Segments?.Any(s => s?["type"]?.ToString() == "record") == true)
            return new(false, "disabled", "语音识别已在统一设置关闭，未投递此语音消息。");
        scopes.Register(incoming.Scope);
        var id = Hash(incoming.Scope.Key + "\n" + incoming.MessageId);
        var fingerprint = Hash(incoming.Text + "\n" + incoming.SpeakerId + "\n" + incoming.Segments?.ToJsonString());
        lock (gate)
        {
            if (ingress.TryGetValue(id, out var previous))
            {
                if (previous.Fingerprint != fingerprint) return new(false, "invalid", "同一消息标识对应了不同内容。");
                return previous.Result.Status == "dispatching" ? new(true, "dispatching") : previous.Result;
            }
            if (ingress.Count >= 4096)
            {
                var oldest = ingress.Where(x => x.Value.Result.Status is not ("dispatching" or "uncertain")).OrderBy(x => x.Value.At).FirstOrDefault();
                if (oldest.Key is null) return new(false, "busy", "协作事件队列包含过多未确认投递，请检查组件状态。");
                ingress.Remove(oldest.Key);
            }
            ingress[id] = new(fingerprint, new(false, "dispatching"), DateTimeOffset.UtcNow);
            Save(ingressFile, ingress);
        }
        CooperationDispatch result;
        try
        {
            UpdateNotice(current.DialogueAgent == "maibot" ? "正在投递 MaiBot 会话" : "AstrBot Agent 正在执行");
            if (current.DialogueAgent == "maibot")
            {
                result = await mai.DeliverAsync(current.MaiUrl, current.BridgeToken, new JsonObject
                {
                    ["protocol"] = Protocol, ["type"] = type, ["taskId"] = id,
                    ["scope"] = incoming.Scope.ToJson(), ["messageId"] = incoming.MessageId,
                    ["sender"] = new JsonObject { ["qq"] = incoming.SpeakerId, ["nickname"] = incoming.DisplayName },
                    ["text"] = incoming.Text, ["segments"] = incoming.Segments?.DeepClone(),
                    ["addressed"] = incoming.Addressed, ["replyToSelf"] = incoming.ReplyToSelf, ["quotesOther"] = incoming.QuotesOther,
                    ["timestamp"] = incoming.Timestamp.ToUnixTimeMilliseconds() / 1000.0
                }, cancellationToken);
            }
            else
            {
                var prompt = type == "proactive" ? "请根据当前会话自然主动交流。主动意图：" + incoming.Text : incoming.Text;
                var answer = await ExecuteAstrAsync(incoming.Scope, prompt, current, cancellationToken, incoming.Segments);
                if (!answer.Ok) result = new(false, "failed", answer.Error);
                else
                {
                    var delivered = await DeliverAsync("astr-" + id, incoming.Scope, answer.Segments ??
                        new JsonArray(new JsonObject { ["type"] = "text", ["data"] = new JsonObject { ["text"] = answer.Text } }), cancellationToken);
                    result = new(delivered.Status == "sent", delivered.Status, delivered.Error);
                }
            }
        }
        catch (OperationCanceledException) { result = new(false, "uncertain", "协作投递已取消，未自动重试。"); }
        catch (Exception e) when (e is IOException or InvalidDataException or HttpRequestException or JsonException)
        { result = new(false, "failed", "协作运行失败（" + e.GetType().Name + "）。"); }
        lock (gate)
        {
            ingress[id] = ingress[id] with { Result = result };
            Save(ingressFile, ingress);
        }
        UpdateNotice(result.Error ?? (result.Status == "accepted" ? "MaiBot 已接纳，等待自主回复" : "协作消息：" + result.Status));
        return result;
    }

    internal CooperationScope BindScope(JsonObject body)
    {
        var scope = CooperationScope.Parse(body["scope"] as JsonObject);
        RequireAllowed(scope);
        return scopes.Bind(scope, Required(body, "streamId", 128));
    }
    internal OutboxResult DeliveryStatus(string deliveryId) => outbox.Get(deliveryId);

    private CooperationScope AstrScope(string sessionId)
    {
        var current = options();
        if (current.DialogueAgent != "astrbot" && !(current.DialogueAgent == "maibot" && current.ToolAgent == "astrbot"))
            throw new InvalidDataException("当前未启用 AstrBot 协作能力。");
        var scope = scopes.ForAstrSession(sessionId);
        RequireAllowed(scope);
        return scope;
    }
    private static string AstrDeliveryId(string sessionId, string deliveryId)
    {
        QqOutbox.ValidateId(deliveryId);
        if (deliveryId.Length > 128) throw new InvalidDataException("延迟投递标识过长。");
        return "astr-late-" + Hash(sessionId) + "-" + deliveryId;
    }
    internal OutboxResult AstrDeliveryStatus(string sessionId, string deliveryId)
    {
        AstrScope(sessionId);
        return outbox.Get(AstrDeliveryId(sessionId, deliveryId));
    }
    internal async Task<OutboxResult> AcceptAstrReplyAsync(JsonObject body, CancellationToken ct)
    {
        if (body.ContainsKey("status") || body.ContainsKey("qqMessageId") || body.ContainsKey("receipts") || body.ContainsKey("fileReceipts")) throw new InvalidDataException("插件不能声明发送成功。");
        var sessionId = Required(body, "sessionId", 128);
        var scope = AstrScope(sessionId);
        var segments = body["segments"] as JsonArray ?? throw new InvalidDataException("缺少延迟任务消息段。");
        return await DeliverAsync(AstrDeliveryId(sessionId, Required(body, "deliveryId", 128)), scope, segments, ct);
    }

    internal async Task<OutboxResult> AcceptReplyAsync(JsonObject body, CancellationToken cancellationToken)
    {
        if (options().DialogueAgent != "maibot") throw new InvalidDataException("当前对话引擎不是 MaiBot。");
        if (body.ContainsKey("status") || body.ContainsKey("qqMessageId") || body.ContainsKey("receipts") || body.ContainsKey("fileReceipts")) throw new InvalidDataException("桥接插件不能声明 QQ 已发送。");
        var scope = scopes.ForMaiStream(Required(body, "streamId", 128));
        var segments = body["segments"] as JsonArray ?? throw new InvalidDataException("缺少 OneBot 消息段。");
        return await DeliverAsync("mai-" + Required(body, "deliveryId", 128), scope, segments, cancellationToken);
    }

    private async Task<OutboxResult> DeliverAsync(string id, CooperationScope scope, JsonArray segments, CancellationToken cancellationToken)
    {
        RequireAllowed(scope);
        if (!QPet.Social.QqBridge.ValidSegments(segments, allowFiles: true))
            throw new InvalidDataException("协作消息段无效或附件过大。");
        // Include queueing in the same bounded budget as media preparation and
        // upload; concurrent requests must not multiply the 60-second deadline.
        using var budget = CancellationTokenSource.CreateLinkedTokenSource(cancellationToken);
        if (segments.Any(s => s?["type"]?.ToString() == "file")) budget.CancelAfter(TimeSpan.FromSeconds(60));
        var fingerprint = Hash(scope.Key + "\n" + segments.ToJsonString());
        OutboxResult result;
        try
        {
            result = await outbox.DeliverAsync(id, fingerprint, async ct =>
            {
                // Recheck immediately before the side effect, including when this
                // callback waited behind another send and settings changed meanwhile.
                if (!options().Allows(scope)) return new("failed", Error: "发送前授权范围已改变。");
                if (!options().TtsEnabled && segments.Any(s => s?["type"]?.ToString() == "record"))
                    return new("failed", Error: "语音输出已在统一设置关闭。");
                JsonArray normalized;
                try { normalized = await CooperationMedia.NormalizeAsync(segments, budget.Token); }
                catch (Exception error) when (error is InvalidDataException or HttpRequestException or IOException or OperationCanceledException)
                {
                    // No sender has been called yet. This is a definite failure,
                    // unlike losing an acknowledgement after an external send.
                    return new("failed", Error: error is InvalidDataException ? error.Message : "媒体准备失败，尚未发送到目标会话。");
                }
                if (scope.Kind == "desktop") return await send(scope, normalized, budget.Token);

                var parts = new List<JsonArray>();
                var group = new JsonArray();
                foreach (var segment in normalized)
                {
                    if (segment?["type"]?.ToString() != "file") { group.Add(segment?.DeepClone()); continue; }
                    if (group.Count > 0) { parts.Add(group); group = new(); }
                    parts.Add(new JsonArray(segment.DeepClone()));
                }
                if (group.Count > 0) parts.Add(group);
                var receipts = new List<QPet.Social.QqDeliveryReceipt>();
                long? lastMessage = null;
                var completed = 0;
                OutboxResult Progress(string status, string? error = null) => new(status, lastMessage, error,
                    receipts.ToArray(), completed, parts.Count);
                outbox.Progress(id, Progress("sending"));
                foreach (var part in parts)
                {
                    if (!options().Allows(scope) || budget.IsCancellationRequested)
                        return Progress("failed", $"已确认 {completed}/{parts.Count} 个动作；其余未发送，授权已改变或总时间已到。不会自动重发。");
                    var receipt = await send(scope, part, budget.Token);
                    if (receipt.Status != "sent")
                        return Progress(receipt.Status == "failed" ? "failed" : "uncertain",
                            $"已确认 {completed}/{parts.Count} 个动作；第 {completed + 1} 个动作{(receipt.Status == "failed" ? "失败" : "回执不确定")}。" +
                            (receipt.Error ?? "不会自动重发。"));
                    var isFile = part[0]?["type"]?.ToString() == "file";
                    QPet.Social.QqDeliveryReceipt confirmed;
                    if (isFile)
                    {
                        var files = receipt.FileReceipts;
                        if (files.Length != 1 || string.IsNullOrWhiteSpace(files[0].FileId) || files[0].MessageId is not null ||
                            files[0].Action != (scope.Kind == "private" ? "upload_private_file" : "upload_group_file") ||
                            files[0].AccountId != scope.BotQq || files[0].TargetId != scope.Id || files[0].Direct != (scope.Kind == "private"))
                            return Progress("uncertain", $"已确认 {completed}/{parts.Count} 个动作；OneBot 未返回与当前会话一致的实际文件 ID。不会自动重发。");
                        confirmed = files[0];
                    }
                    else
                    {
                        if (receipt.QqMessageId is null)
                            return Progress("uncertain", $"已确认 {completed}/{parts.Count} 个动作；OneBot 未返回实际 QQ 消息 ID。不会自动重发。");
                        lastMessage = receipt.QqMessageId;
                        confirmed = new(scope.Kind == "private" ? "send_private_msg" : "send_group_msg", scope.BotQq, scope.Id,
                            scope.Kind == "private", MessageId: lastMessage.Value.ToString(System.Globalization.CultureInfo.InvariantCulture));
                    }
                    receipts.Add(confirmed with { Part = completed });
                    completed++;
                    outbox.Progress(id, Progress("sending"));
                }
                return Progress("sent");
            }, budget.Token);
        }
        catch (OperationCanceledException) when (budget.IsCancellationRequested)
        {
            // The semaphore may have been canceled before this request created
            // an entry. Existing in-flight/finished receipts are authoritative.
            result = outbox.Get(id, fingerprint);
            if (result.Status == "unknown") result = new("failed", Error: "发送队列等待已取消或超时；此投递尚未发送。");
        }
        UpdateNotice(result.Error ?? "协作消息：" + result.Status);
        return result;
    }

    internal async Task<AstrBotToolResult> RunAstrToolAsync(JsonObject body, CancellationToken cancellationToken)
    {
        var current = options();
        if (current.DialogueAgent != "maibot" || current.ToolAgent != "astrbot") return new(false, "", "当前未启用 MaiBot → AstrBot 工具链。");
        var scope = scopes.ForMaiStream(Required(body, "streamId", 128));
        RequireAllowed(scope);
        var id = Required(body, "taskId", 128);
        var query = Required(body, "query", 16000);
        var fingerprint = Hash(scope.Key + "\n" + query);
        Task<AstrBotToolResult> task;
        lock (gate)
        {
            if (tools.TryGetValue(id, out var previous))
            {
                if (previous.Fingerprint != fingerprint) throw new InvalidDataException("工具任务标识已被使用。");
                if (previous.Result is not null) return previous.Result;
                if (!runningTools.TryGetValue(id, out task!)) return new(false, "", "此工具任务上次在回执前中断，不会自动重试。");
            }
            else
            {
                if (tools.Count >= 512)
                {
                    var oldest = tools.Where(x => x.Value.Result is not null).OrderBy(x => x.Value.At).FirstOrDefault();
                    if (oldest.Key is null) return new(false, "", "协作工具任务队列已满。");
                    tools.Remove(oldest.Key);
                }
                tools[id] = new(fingerprint, null, DateTimeOffset.UtcNow);
                Save(toolsFile, tools);
                task = ExecuteToolAndRecordAsync(id, scope, query, current, cancellationToken);
                runningTools[id] = task;
            }
        }
        return await task;
    }

    private async Task<AstrBotToolResult> ExecuteToolAndRecordAsync(string id, CooperationScope scope, string query, CooperationOptions current, CancellationToken cancellationToken)
    {
        // Leave the registry lock before running callbacks or HTTP completions.
        await Task.Yield();
        UpdateNotice("MaiBot 正在调用 AstrBot Agent 工具");
        AstrBotToolResult result;
        try
        {
            result = await ExecuteAstrAsync(scope, query, current, cancellationToken);
            if (result.Ok && result.Segments?.Any(s => s?["type"]?.ToString() is "image" or "record" or "video" or "file") == true)
            {
                var media = new JsonArray(result.Segments.Where(s => s?["type"]?.ToString() != "text").Select(s => s?.DeepClone()).ToArray());
                var delivery = await DeliverAsync("astr-tool-" + id, scope, media, cancellationToken);
                result = delivery.Status == "sent"
                    ? result with { Text = result.Text + "\n[工具附件已通过 Q-PET 投递到当前会话。]", Segments = null }
                    : new(false, "", delivery.Error ?? "工具附件未获发送回执，不会自动重发。");
            }
        }
        catch (OperationCanceledException) { result = new(false, "", "工具任务已取消。"); }
        catch (Exception e) when (e is IOException or InvalidDataException or HttpRequestException or JsonException)
        { result = new(false, "", "工具任务失败（" + e.GetType().Name + "）。"); }
        lock (gate) { tools[id] = tools[id] with { Result = result }; Save(toolsFile, tools); }
        runningTools.TryRemove(id, out _);
        UpdateNotice(result.Ok ? "AstrBot 工具已完成，结果已返回 MaiBot" : result.Error ?? "AstrBot 工具失败");
        return result;
    }

    private async Task<AstrBotToolResult> ExecuteAstrAsync(CooperationScope scope, string query, CooperationOptions current, CancellationToken cancellationToken, JsonArray? inputSegments = null)
    {
        var lane = astrLanes.GetOrAdd(scope.Key, _ => new(1, 1));
        await lane.WaitAsync(cancellationToken);
        try
        {
            RequireAllowed(scope);
            return await astr.ExecuteAsync(current.AstrBotAgentUrl, current.AstrBotApiKey, current.AstrBotKeyId,
                scope.AstrSessionId, current.AstrBotConfigId, query, cancellationToken, inputSegments);
        }
        finally { lane.Release(); }
    }

    internal object PetState(string sessionId)
    {
        var scope = scopes.ForAstrSession(sessionId);
        RequireAllowed(scope);
        return petState?.Invoke(scope) ?? new { name = "Q-PET", mode = "cooperative", scope = scope.Kind };
    }
    internal bool PetAction(string sessionId, string action)
    {
        var scope = scopes.ForAstrSession(sessionId);
        RequireAllowed(scope);
        if (action is not ("doze" or "stretch" or "coffee" or "inspect" or "snack" or "blush" or "cube" or "surprise")) throw new InvalidDataException("不支持的角色动作。");
        return petAction?.Invoke(scope, action) == true;
    }
    private void RequireAllowed(CooperationScope scope)
    {
        if (!options().Allows(scope)) throw new InvalidDataException("此聊天范围当前未获协作授权。");
    }
    private void UpdateNotice(string value) { notice = value; Changed?.Invoke(); }
    internal static string Required(JsonObject value, string key, int limit)
    {
        if (value[key] is not JsonValue v || !v.TryGetValue<string>(out var text) || string.IsNullOrWhiteSpace(text) || text.Length > limit) throw new InvalidDataException("无效的协作字段：" + key);
        return text;
    }
    private static string Hash(string value) => Convert.ToHexString(SHA256.HashData(Encoding.UTF8.GetBytes(value))).ToLowerInvariant();
    private static Dictionary<string, T> ReadRecords<T>(string file) => File.Exists(file) ? JsonSerializer.Deserialize<Dictionary<string, T>>(File.ReadAllText(file)) ?? [] : [];
    private static void Save<T>(string file, T value) { File.WriteAllText(file + ".tmp", JsonSerializer.Serialize(value)); File.Move(file + ".tmp", file, true); }
    public void Dispose() { http.Dispose(); }
    public ValueTask DisposeAsync() { Dispose(); return ValueTask.CompletedTask; }
}
