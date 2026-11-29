using System.Net;
using System.Text.Json;
using System.Text.Json.Nodes;

namespace QPet.Integration;

internal sealed class CooperationHost(CompanionOrchestrator orchestrator)
{
    private static readonly JsonSerializerOptions Json = new(JsonSerializerDefaults.Web);
    internal CompanionOrchestrator Orchestrator => orchestrator;

    internal void Map(WebApplication app)
    {
        var group = app.MapGroup("/bridge/v1");
        group.MapPost("/handshake", (JsonObject body) =>
        {
            if (body["protocol"]?.GetValue<string>() != "qpet-cooperation-v1")
                return Results.BadRequest(new { error = "不支持的协作协议版本。" });
            return Results.Json(new { ok = true, protocol = "qpet-cooperation-v1" }, Json);
        });
        group.MapPost("/streams/bind", (JsonObject body) =>
        {
            try { return Results.Json(new { ok = true, key = orchestrator.BindScope(body["scope"] as JsonObject).Key }, Json); }
            catch (InvalidDataException e) { return Results.BadRequest(new { error = e.Message }); }
        });
        group.MapPost("/deliveries", (JsonObject body) =>
        {
            try { return Results.Json(orchestrator.AcceptReply(body), Json); }
            catch (InvalidDataException e) { return Results.BadRequest(new { error = e.Message }); }
        });
        group.MapGet("/deliveries/{taskId}", (string taskId) => Results.Json(orchestrator.DeliveryStatus(taskId), Json));
        group.MapPost("/tools/astrbot", async (JsonObject body, CancellationToken cancellationToken) =>
        {
            try
            {
                var taskId = body["taskId"]?.GetValue<string>() ?? throw new InvalidDataException("缺少任务标识。");
                var tool = body["tool"]?.GetValue<string>() ?? throw new InvalidDataException("缺少工具名称。");
                var scope = orchestrator.BindScope(body["scope"] as JsonObject);
                var call = orchestrator.RegisterTool(taskId, tool, body["arguments"] as JsonObject, scope);
                return Results.Json(new { ok = true, taskId = call.TaskId, tool = call.Tool }, Json);
            }
            catch (InvalidDataException e) { return Results.BadRequest(new { error = e.Message }); }
        });
        group.MapGet("/pet/state", () => Results.Json(new { name = "Q-PET", mode = "cooperative" }, Json));
        group.MapPost("/pet/actions", (JsonObject body) =>
        {
            var action = body["action"]?.GetValue<string>();
            if (action is not ("idle" or "attention" or "reply"))
                return Results.BadRequest(new { error = "不支持的角色动作。" });
            return Results.Json(new { ok = true, action }, Json);
        });
    }
}