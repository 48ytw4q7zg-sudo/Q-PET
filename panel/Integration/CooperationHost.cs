using System.Net;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using System.Text.Json.Nodes;
using Microsoft.AspNetCore.Hosting.Server;
using Microsoft.AspNetCore.Hosting.Server.Features;

namespace QPet.Integration;

// A separate, authenticated loopback server. The browser panel's origin/session
// protections remain untouched; a magic header never bypasses them.
internal sealed class CooperationHost(CompanionOrchestrator orchestrator) : IAsyncDisposable
{
    private static readonly JsonSerializerOptions Json = new(JsonSerializerDefaults.Web);
    private WebApplication? app;
    internal int Port { get; private set; }
    internal CompanionOrchestrator Orchestrator => orchestrator;

    internal async Task StartAsync(int port, CancellationToken cancellationToken = default)
    {
        if (app is not null) return;
        var builder = WebApplication.CreateSlimBuilder(new WebApplicationOptions { Args = [] });
        builder.Logging.ClearProviders();
        builder.WebHost.ConfigureKestrel(server =>
        {
            server.Listen(IPAddress.Loopback, port);
            server.Limits.MaxRequestBodySize = 8 * 1024 * 1024;
            server.Limits.RequestHeadersTimeout = TimeSpan.FromSeconds(10);
        });
        var server = builder.Build();
        server.Use(async (context, next) =>
        {
            context.Response.Headers.CacheControl = "no-store";
            var current = orchestrator.CurrentOptions;
            var auth = context.Request.Headers.Authorization.ToString();
            var expected = "Bearer " + current.BridgeToken;
            if (context.Connection.RemoteIpAddress is null || !IPAddress.IsLoopback(context.Connection.RemoteIpAddress) ||
                context.Request.Headers.ContainsKey("Origin") || current.BridgeToken.Length < 32 || auth.Length > 512 ||
                !CryptographicOperations.FixedTimeEquals(Encoding.UTF8.GetBytes(auth), Encoding.UTF8.GetBytes(expected)))
            { context.Response.StatusCode = 401; return; }
            if (!current.Enabled) { context.Response.StatusCode = 503; await context.Response.WriteAsJsonAsync(new { error = "协作模式未启用。" }, cancellationToken: context.RequestAborted); return; }
            if (context.Request.Method == "POST" && !context.Request.HasJsonContentType()) { context.Response.StatusCode = 415; return; }
            try { await next(context); }
            catch (Exception e) when (e is InvalidDataException or JsonException or InvalidOperationException or FormatException)
            {
                if (context.Response.HasStarted) throw;
                context.Response.StatusCode = 400;
                await context.Response.WriteAsJsonAsync(new { error = e is InvalidDataException ? e.Message : "协作请求格式无效。" }, cancellationToken: context.RequestAborted);
            }
        });
        var group = server.MapGroup("/bridge/v1");
        group.MapPost("/handshake", (JsonObject body) =>
        {
            CheckProtocol(body);
            orchestrator.MaiHandshake();
            var current = orchestrator.CurrentOptions;
            return Results.Json(new { ok = true, protocol = CompanionOrchestrator.Protocol, dialogueAgent = current.DialogueAgent,
                toolAgent = current.ToolAgent, qqEnabled = current.QqEnabled, botQQ = current.BotQq }, Json);
        });
        group.MapPost("/streams/bind", (JsonObject body) =>
        {
            CheckProtocol(body);
            return Results.Json(new { ok = true, key = orchestrator.BindScope(body).Key }, Json);
        });
        group.MapPost("/deliveries", async (JsonObject body, CancellationToken ct) =>
        {
            CheckProtocol(body);
            return Results.Json(await orchestrator.AcceptReplyAsync(body, ct), Json);
        });
        group.MapGet("/deliveries/{deliveryId}", (string deliveryId) => Results.Json(orchestrator.DeliveryStatus("mai-" + deliveryId), Json));
        object AstrReceipt(OutboxResult result) => new
        {
            ok = result.Status == "sent",
            status = result.Status switch { "unknown" => "not_found", "sending" => "pending", _ => result.Status },
            receipt = result.QqMessageId, error = result.Error,
            receipts = result.Receipts ?? [], fileReceipts = result.FileReceipts,
            completedActions = result.CompletedActions, totalActions = result.TotalActions
        };
        group.MapGet("/astrbot/native-event", () => orchestrator.NativeEvents.Claim() is { } value
            ? Results.Json(value, Json) : Results.NoContent());
        group.MapPost("/astrbot/native-event/reply", async (JsonObject body, CancellationToken ct) =>
        {
            if (body.Count != 3 || CompanionOrchestrator.Required(body, "protocol", 32) != AstrBotNativeEvents.Protocol)
                throw new InvalidDataException("原生 QQ 事件回复格式无效。");
            var id = CompanionOrchestrator.Required(body, "eventId", 64);
            var text = CompanionOrchestrator.Required(body, "text", 2000);
            return Results.Json(AstrReceipt(await orchestrator.ReplyToNativeEventAsync(id, text, ct)), Json);
        });
        group.MapPost("/astrbot/deliveries", async (JsonObject body, CancellationToken ct) =>
        {
            CheckProtocol(body);
            return Results.Json(AstrReceipt(await orchestrator.AcceptAstrReplyAsync(body, ct)), Json);
        });
        group.MapGet("/astrbot/deliveries/{deliveryId}", (string deliveryId, string sessionId) =>
            Results.Json(AstrReceipt(orchestrator.AstrDeliveryStatus(sessionId, deliveryId)), Json));
        group.MapPost("/tools/astrbot", async (JsonObject body, CancellationToken ct) =>
        {
            CheckProtocol(body);
            var result = await orchestrator.RunAstrToolAsync(body, ct);
            return Results.Json(new { ok = result.Ok, content = result.Text, error = result.Error }, Json);
        });
        group.MapGet("/pet/state", (string sessionId) => Results.Json(orchestrator.PetState(sessionId), Json));
        group.MapPost("/pet/actions", (JsonObject body) =>
        {
            CheckProtocol(body);
            var action = CompanionOrchestrator.Required(body, "action", 32);
            var ok = orchestrator.PetAction(CompanionOrchestrator.Required(body, "sessionId", 128), action);
            return Results.Json(new { ok, action, error = ok ? null : "桌宠动作入口当前不可用。" }, Json);
        });
        group.MapGet("/status", () => Results.Json(new { state = orchestrator.Snapshot, tasks = orchestrator.RecentTasks }, Json));
        try
        {
            await server.StartAsync(cancellationToken);
            app = server;
            var address = server.Services.GetRequiredService<IServer>().Features.Get<IServerAddressesFeature>()?.Addresses.FirstOrDefault();
            Port = address is null ? port : new Uri(address).Port;
        }
        catch { await server.DisposeAsync(); throw; }
    }
    private static void CheckProtocol(JsonObject body)
    {
        if (body["protocol"]?.GetValue<string>() != CompanionOrchestrator.Protocol) throw new InvalidDataException("不支持的协作协议版本。");
    }
    public async ValueTask DisposeAsync()
    {
        if (app is null) return;
        using var timeout = new CancellationTokenSource(TimeSpan.FromSeconds(5));
        try { await app.StopAsync(timeout.Token); }
        finally { await app.DisposeAsync(); app = null; }
    }
}
