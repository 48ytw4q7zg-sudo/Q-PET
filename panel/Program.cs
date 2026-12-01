using System.Diagnostics;
using System.IO.Pipes;
using System.Net;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using Microsoft.AspNetCore.Hosting.Server;
using Microsoft.AspNetCore.Hosting.Server.Features;
using Microsoft.AspNetCore.Http.Features;
using QPet.Social;
using QPet.Integration;

namespace QPet;

internal sealed record ProviderChoice(string Key);
internal sealed record ModelChoice(string Model);
internal static class Program
{
    private static readonly string DataDirectory = AppPaths.Data;
    private static readonly string AppDirectory = AppContext.BaseDirectory;
    private static readonly string BuildIdentity = Convert.ToHexString(SHA256.HashData(Encoding.UTF8.GetBytes(AppDirectory.ToUpperInvariant()))) + " ";
    private static readonly string PipeName = "QPet.Codex." + Convert.ToHexString(SHA256.HashData(Encoding.UTF8.GetBytes(DataDirectory.ToUpperInvariant())))[..20];
    private static readonly JsonSerializerOptions Json = new(JsonSerializerDefaults.Web);

    public static async Task<int> Main(string[] args)
    {
        try
        {
            if (args is ["--program-lease-protocol"]) { Console.WriteLine(ProgramLease.Protocol); return 0; }
            if (args is ["--active-program-protocol"]) { Console.WriteLine(ProgramLease.Protocol); return 0; }
            if (args is ["--program-lease"])
            {
                using var lease = ProgramLease.Acquire(AppPaths.Home, typeof(Program).Assembly.Location,
                    Environment.GetEnvironmentVariable("Q_PET_PROGRAM_UPDATE_TOKEN"));
                Console.WriteLine("LEASED");
                await Console.Out.FlushAsync();
                await Console.In.ReadLineAsync();
                return 0;
            }
            // Existing lease-aware MCP registrations may still name a retained
            // build. Delegate all serving/configuration commands to the current
            // installed assembly while preserving the existing stdio transport.
            if (ProgramLease.ResolveActive(AppPaths.Home) is { } active &&
                !string.Equals(active.Assembly, typeof(Program).Assembly.Location,
                    OperatingSystem.IsWindows() ? StringComparison.OrdinalIgnoreCase : StringComparison.Ordinal))
            {
                var launch = new ProcessStartInfo(active.Dotnet) { UseShellExecute = false, WorkingDirectory = Path.GetDirectoryName(active.Assembly)! };
                launch.ArgumentList.Add(active.Assembly);
                foreach (var argument in args) launch.ArgumentList.Add(argument);
                using var selected = Process.Start(launch) ?? throw new IOException("无法启动当前 Q-PET 程序。");
                await selected.WaitForExitAsync();
                return selected.ExitCode;
            }
            if (args is ["--serve"]) { await ServeAsync(); return 0; }
            if (args is ["--url"]) { Console.WriteLine(await OpenAsync()); return 0; }
            if (args is ["--activate-build"]) { Console.WriteLine(await ActivateBuildAsync()); return 0; }
            if (args is ["--desktop"]) return DesktopLauncher.Open()?0:2;
            if (args is ["--stop-panel"]) { await StopPanelAsync(); return 0; }
            if (args is ["--model-smoke"]) {
                using var lease=ProgramLease.Acquire(AppPaths.Home,typeof(Program).Assembly.Location,Environment.GetEnvironmentVariable("Q_PET_PROGRAM_UPDATE_TOKEN"));
                using var model=new LocalModel(Path.Combine(DataDirectory,"social"));var id=model.Describe().DefaultModel;
                var (plan,status)=await model.DecideAsync(new("test","1","测试","你好，只回一句短句",true,true,false,false,null,DateTimeOffset.UtcNow),new([],[],null,[],null),id,256,CancellationToken.None);
                Console.WriteLine(JsonSerializer.Serialize(new{model=id,maxOutputTokens=256,validDecision=plan?.Lines.Count>0,status},Json)); return plan?.Lines.Count>0?0:1;
            }
            if (args is ["--use-core" or "--use-model", var path]) {
                using var lease=ProgramLease.Acquire(AppPaths.Home,typeof(Program).Assembly.Location,Environment.GetEnvironmentVariable("Q_PET_PROGRAM_UPDATE_TOKEN"));
                new ModelLibrary(DataDirectory, AppDirectory).Select(args[0], path); Console.WriteLine("Q-PET model configuration saved."); return 0;
            }
            if (args is [] or ["--mcp"]) { await McpAsync(); return 0; }
            Console.Error.WriteLine("QPet.Panel --mcp | --url | --use-core FILE | --use-model FILE"); return 2;
        }
        catch (Exception ex) when (ex is IOException or InvalidDataException or UnauthorizedAccessException or ArgumentException or InvalidOperationException or TimeoutException or JsonException)
        { Console.Error.WriteLine("Q-PET: " + ex.Message); return 1; }
    }

    private static async Task<string?> PipeRequestAsync(string command, int milliseconds)
    {
        using var pipe = new NamedPipeClientStream(".", PipeName, PipeDirection.InOut, PipeOptions.Asynchronous | PipeOptions.CurrentUserOnly);
        using var timeout = new CancellationTokenSource(milliseconds);
        try
        {
            await pipe.ConnectAsync(timeout.Token);
            await pipe.WriteAsync(Encoding.ASCII.GetBytes(command + "\n"), timeout.Token);
            using var reader = new StreamReader(pipe, Encoding.UTF8);
            return await reader.ReadLineAsync(timeout.Token);
        }
        catch (Exception ex) when (ex is IOException or OperationCanceledException or TimeoutException) { return null; }
    }

    private static async Task<string?> FindPanelAsync(int milliseconds)
    {
        var text = await PipeRequestAsync("OPEN", milliseconds);
        return PanelAddress(text);
    }

    private static string? PanelAddress(string? text) =>
        Uri.TryCreate(text, UriKind.Absolute, out var uri) && uri.Scheme == "http" && uri.Host == "127.0.0.1" &&
        uri.Port > 0 && uri.PathAndQuery == "/" && uri.UserInfo.Length == 0 && uri.Fragment.Length == 0 ? uri.AbsoluteUri : null;

    // Called by the installer after every persistent entry point points at the new directory.
    // A live desktop window can reopen a server during handover, so verify the serving build itself.
    private static async Task<string> ActivateBuildAsync()
    {
        var started = Stopwatch.GetTimestamp();
        while (Stopwatch.GetElapsedTime(started) < TimeSpan.FromSeconds(18))
        {
            var active = await PipeRequestAsync("BUILD", 400);
            if (active?.StartsWith(BuildIdentity, StringComparison.Ordinal) == true &&
                PanelAddress(active[BuildIdentity.Length..]) is { } url) return url;
            if (active is not null) await PipeRequestAsync("STOP", 950);
            else if (!PanelExists()) await OpenAsync();
            await Task.Delay(125);
        }
        throw new TimeoutException("安装后未能验证正在运行的 Q-PET 版本。");
    }

    private static bool PanelExists()
    {
        if (!Mutex.TryOpenExisting(@"Local\" + PipeName, out var handle)) return false;
        handle.Dispose();
        return true;
    }

    private static async Task StopPanelAsync()
    {
        if (!PanelExists()) return;
        for (int attempt=0; attempt<5 && PanelExists(); attempt++)
        {
            if (await PipeRequestAsync("STOP", 950)=="STOPPED") break;
            await Task.Delay(150);
        }
        for (int attempt=0; attempt<48 && PanelExists(); attempt++) await Task.Delay(125);
        if (PanelExists()) throw new TimeoutException("旧 Q-PET 面板尚未退出。");
    }

    private static async Task<string> OpenAsync()
    {
        // A long-lived MCP client can survive several updates. Resolve on each
        // request, then bind the selection under its program read lease.
        var active = ProgramLease.ResolveActive(AppPaths.Home);
        var assembly = active?.Assembly ?? typeof(Program).Assembly.Location;
        using var lease = ProgramLease.Acquire(AppPaths.Home, assembly,
            Environment.GetEnvironmentVariable("Q_PET_PROGRAM_UPDATE_TOKEN"));
        if (await FindPanelAsync(180) is { } open) return open;
        var start = new ProcessStartInfo(active?.Dotnet ?? Environment.ProcessPath!)
        {
            // ShellExecute detaches this local helper from the MCP stdio pipe on Windows.
            UseShellExecute = true,
            WindowStyle = ProcessWindowStyle.Hidden,
            WorkingDirectory = Path.GetDirectoryName(assembly)!
        };
        start.ArgumentList.Add(assembly); start.ArgumentList.Add("--serve");
        using var child = Process.Start(start) ?? throw new InvalidOperationException("无法启动本机面板。");
        for (var attempt = 0; attempt < 16; attempt++) if (await FindPanelAsync(650) is { } ready) return ready;
        throw new TimeoutException("本机面板未就绪。");
    }

    private static async Task AnnounceAsync(string url, IHostApplicationLifetime lifetime)
    {
        var ct = lifetime.ApplicationStopping;
        while (!ct.IsCancellationRequested)
        {
            using var pipe = new NamedPipeServerStream(PipeName, PipeDirection.InOut, 1, PipeTransmissionMode.Byte, PipeOptions.Asynchronous | PipeOptions.CurrentUserOnly);
            await pipe.WaitForConnectionAsync(ct);
            using var readTime = CancellationTokenSource.CreateLinkedTokenSource(ct); readTime.CancelAfter(1200);
            try
            {
                using var reader = new StreamReader(pipe, Encoding.ASCII, leaveOpen: true);
                var command = await reader.ReadLineAsync(readTime.Token);
                var reply = command switch { "OPEN" => url, "BUILD" => BuildIdentity + url, "STOP" => "STOPPED", _ => "UNKNOWN" };
                await pipe.WriteAsync(Encoding.UTF8.GetBytes(reply + "\n"), ct); await pipe.FlushAsync(ct);
                if (command == "STOP") lifetime.StopApplication();
            }
            catch (OperationCanceledException) when (!ct.IsCancellationRequested) { }
            catch (IOException) { /* Client closed after discovering the listener. */ }
        }
    }

    private static async Task ServeAsync()
    {
        using var programLease = ProgramLease.Acquire(AppPaths.Home, typeof(Program).Assembly.Location,
            Environment.GetEnvironmentVariable("Q_PET_PROGRAM_UPDATE_TOKEN"));
        using var single = new Mutex(false, @"Local\" + PipeName, out bool created);
        if (!created) return;
        var builder = WebApplication.CreateSlimBuilder();
        builder.Logging.ClearProviders();
        builder.WebHost.ConfigureKestrel(o => { o.AddServerHeader = false; o.Limits.MaxRequestBodySize = 16 * 1024; o.Listen(IPAddress.Loopback, 0); });
        await using var app = builder.Build();
        var models = new ModelLibrary(DataDirectory, AppDirectory); models.Refresh();
        var sessions = Environment.GetEnvironmentVariable("Q_PET_SESSIONS_DIR") ?? Path.Combine(Environment.GetEnvironmentVariable("CODEX_HOME") ?? Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.UserProfile), ".codex"), "sessions");
        await using var service = new PanelService(DataDirectory, sessions, models);
        using var suite = new CompanionSuite(DataDirectory, AppPaths.Home);
        CooperationHost? bridgeHost=null;
        string? bridgeError=null;
        var bridgeRetry=DateTimeOffset.MinValue;
        async Task SyncBridgeAsync(CancellationToken token)
        {
            var desired=service.Social.Cooperation.Enabled?service.Social.CooperationPort:0;
            if(bridgeHost is not null&&bridgeHost.Port==desired)return;
            if(bridgeHost is not null){await bridgeHost.DisposeAsync();bridgeHost=null;}
            if(desired==0){bridgeError=null;return;}
            if(DateTimeOffset.UtcNow<bridgeRetry)return;
            var candidate=new CooperationHost(service.Social.Cooperation);
            try{await candidate.StartAsync(desired,token);bridgeHost=candidate;bridgeError=null;}
            catch(Exception error)when(error is IOException or InvalidOperationException or System.Net.Sockets.SocketException){
                await candidate.DisposeAsync();
                bridgeError=$"协作端口 {desired} 未能监听，请关闭占用此端口的旧实例或在统一配置修改端口。";
                bridgeRetry=DateTimeOffset.UtcNow.AddSeconds(10);
            }
        }
        var lastRequest = Stopwatch.GetTimestamp();
        app.Use(async (context, next) =>
        {
            var req = context.Request;
            var address = $"127.0.0.1:{context.Connection.LocalPort}";
            if (context.Connection.RemoteIpAddress is not { } remote || !IPAddress.IsLoopback(remote) || req.Host.Value != address)
            { context.Response.StatusCode = 403; return; }
            var origin = req.Headers.Origin.ToString(); var site = req.Headers["Sec-Fetch-Site"].ToString();
            bool page = req.Path == "/" && req.Method == "GET";
            if ((origin.Length > 0 && origin != "http://" + address) || (!page && site is "cross-site" or "same-site") ||
               (req.Method == "POST" && (origin != "http://" + address || req.Headers["X-Q-Pet"] != "panel" || !req.HasJsonContentType())))
            { context.Response.StatusCode = 403; return; }
            // Only the authenticated same-origin conversation upload needs the
            // larger body. Ordinary settings keep their 16 KiB ceiling.
            if(req.Method=="POST"&&req.Path=="/api/talk"&&context.Features.Get<IHttpMaxRequestBodySizeFeature>() is { IsReadOnly:false } bodyLimit)
                bodyLimit.MaxRequestBodySize=8*1024*1024;
            Interlocked.Exchange(ref lastRequest, Stopwatch.GetTimestamp());
            context.Response.Headers["X-Content-Type-Options"] = "nosniff";
            context.Response.Headers["Referrer-Policy"] = "no-referrer";
            context.Response.Headers.CacheControl = "no-store";
            context.Response.Headers["Content-Security-Policy"] = "default-src 'none'; script-src 'self' 'unsafe-eval' 'wasm-unsafe-eval'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; media-src 'self'; connect-src 'self'; font-src 'self'; worker-src 'self' blob:; base-uri 'none'; form-action 'none'; frame-ancestors 'self'";
            try { await next(context); }
            catch(BadHttpRequestException ex)when(!context.Response.HasStarted){
                context.Response.StatusCode=ex.StatusCode;
                await context.Response.WriteAsJsonAsync(new{error=ex.StatusCode==413?"请求超过此接口允许的大小。":"HTTP 请求格式无效。"});
            }
            catch (Exception ex) when (!context.Response.HasStarted && ex is ArgumentException or JsonException or InvalidDataException or IOException or UnauthorizedAccessException)
            {
                context.Response.StatusCode = ex is ArgumentException or JsonException ? 400 : 422;
                await context.Response.WriteAsJsonAsync(new { error = ex is ArgumentException or SuiteOperationException ? ex.Message : "本机资源或数据无效，请核对后重试。" });
            }
        });
        app.MapGet("/api/state", async (CancellationToken ct) => Results.Json(await service.ReadAsync(ct), Json));
        app.MapGet("/api/suite", async (CancellationToken ct) => Results.Json(await suite.StateAsync(ct), Json));
        app.MapGet("/api/suite/astrbot-configs", async (CancellationToken ct) => Results.Json(await suite.AstrBotConfigurationsAsync(ct), Json));
        app.MapGet("/api/suite/upstreams", () => Results.Json(suite.UpstreamState(), Json));
        app.MapPost("/api/suite/upstreams/check", async (CancellationToken ct) => Results.Json(await suite.CheckUpstreamsAsync(ct), Json));
        app.MapGet("/api/suite/upstreams/review", () => Results.Json(suite.ReviewState(), Json));
        app.MapPost("/api/suite/upstreams/review/run", async (HttpRequest request, CancellationToken ct) =>
        {
            await RequireEmptyMaintenanceRequest(request, ct);
            return Results.Json(await suite.StartReviewAsync(app.Lifetime.ApplicationStopping, ct), Json);
        });
        app.MapPost("/api/suite/upstreams/review/settings", async (HttpRequest request, CancellationToken ct) =>
        {
            using var body = await JsonDocument.ParseAsync(request.Body, cancellationToken: ct);
            var value = body.RootElement;
            if (value.ValueKind != JsonValueKind.Object || value.EnumerateObject().Count() != 1 ||
                !value.TryGetProperty("enabled", out var enabled) || enabled.ValueKind is not (JsonValueKind.True or JsonValueKind.False))
                throw new ArgumentException("请提供明确的每周分析开关。");
            return Results.Json(suite.ConfigureReview(enabled.GetBoolean()), Json);
        });
        app.MapPost("/api/suite/upstreams/review/ack", async (HttpRequest request, CancellationToken ct) =>
        {
            using var body = await JsonDocument.ParseAsync(request.Body, cancellationToken: ct);
            var value = body.RootElement;
            if (value.ValueKind != JsonValueKind.Object || value.EnumerateObject().Count() != 1 ||
                !value.TryGetProperty("reportId", out var id) || id.ValueKind != JsonValueKind.String ||
                id.GetString() is not { Length: > 0 and <= 80 } reportId)
                throw new ArgumentException("请指定当前报告，再标记已读。");
            return Results.Json(suite.AcknowledgeReview(reportId), Json);
        });
        // Keep safe reads out of the GET asset catch-all; only POST can claim.
        app.MapMethods("/api/suite/upstreams/review/notice", [HttpMethods.Get, HttpMethods.Head], (HttpResponse response) =>
        {
            response.Headers.Allow = HttpMethods.Post;
            return Results.StatusCode(StatusCodes.Status405MethodNotAllowed);
        });
        app.MapPost("/api/suite/upstreams/review/notice", async (HttpRequest request, CancellationToken ct) =>
        {
            using var body = await JsonDocument.ParseAsync(request.Body, cancellationToken: ct);
            var value = body.RootElement;
            if (value.ValueKind != JsonValueKind.Object || value.EnumerateObject().Count() != 1 ||
                !value.TryGetProperty("reportId", out var id) || id.ValueKind != JsonValueKind.String ||
                id.GetString() is not { Length: 32 } reportId || reportId.Any(character => !char.IsAsciiHexDigitLower(character)))
                throw new ArgumentException("请指定当前报告，再领取桌宠提醒。");
            return Results.Json(suite.ClaimReviewNotice(reportId), Json);
        });
        app.MapGet("/api/suite/upstreams/update", () => Results.Json(suite.UpdateState(), Json));
        app.MapPost("/api/suite/upstreams/update/preview", async (HttpRequest request, CancellationToken ct) =>
        {
            using var body = await JsonDocument.ParseAsync(request.Body, cancellationToken: ct);
            var value = body.RootElement;
            if (value.ValueKind != JsonValueKind.Object) throw new ArgumentException("请选择组件稳定、整套稳定或高级更新模式。");
            var fields = value.EnumerateObject().ToArray();
            var mode = "stable";
            if (fields.Length != 0)
            {
                if (fields.Length != 1 || fields[0].Name != "mode" || fields[0].Value.ValueKind != JsonValueKind.String ||
                    fields[0].Value.GetString() is not ("stable" or "advanced" or "whole" or "whole-release"))
                    throw new ArgumentException("预览仅接受组件稳定、整套稳定或高级更新模式，不接受自定义路径、仓库或命令。");
                mode = fields[0].Value.GetString()!;
            }
            return Results.Json(await suite.PreviewUpdateAsync(mode, ct), Json);
        });
        app.MapPost("/api/suite/upstreams/update", async (HttpRequest request, CancellationToken ct) =>
        {
            using var body = await JsonDocument.ParseAsync(request.Body, cancellationToken: ct);
            var value = body.RootElement;
            if (value.ValueKind != JsonValueKind.Object || value.EnumerateObject().Count() != 3 ||
                !value.TryGetProperty("planId", out var id) || id.ValueKind != JsonValueKind.String || id.GetString() is not { Length: 32 } planId ||
                !value.TryGetProperty("planHash", out var hash) || hash.ValueKind != JsonValueKind.String || hash.GetString() is not { Length: 64 } planHash ||
                !value.TryGetProperty("confirmAdvanced", out var advanced) || advanced.ValueKind is not (JsonValueKind.True or JsonValueKind.False))
                throw new ArgumentException("请先查看预览，再确认相同的计划编号、校验值和高级模式选择。");
            return Results.Json(await suite.ConfirmUpdateAsync(planId, planHash, advanced.GetBoolean(), ct), Json);
        });
        app.MapPost("/api/suite/upstreams/rollback", async (HttpRequest request, CancellationToken ct) =>
        {
            await RequireEmptyMaintenanceRequest(request, ct);
            return Results.Json(await suite.RollbackUpdateAsync(ct), Json);
        });
        app.MapPost("/api/suite/upstreams/recover", async (HttpRequest request, CancellationToken ct) =>
        {
            await RequireEmptyMaintenanceRequest(request, ct);
            return Results.Json(await suite.RecoverUpdateAsync(ct), Json);
        });
        app.MapGet("/api/cooperation",()=>Results.Json(new{
            runtime=service.Social.Cooperation.Snapshot,tasks=service.Social.Cooperation.RecentTasks,
            host=new{running=bridgeHost is not null,port=bridgeHost?.Port,error=bridgeError}},Json));
        app.MapPost("/api/cooperation/test",async(CancellationToken ct)=>Results.Json(await service.Social.TestDialogueAsync(ct),Json));
        app.MapGet("/api/cooperation/media/{id}",(string id,HttpContext context)=>{
            var media=service.Social.Media(id);
            if(media is null)return Results.NotFound();
            var (path,meta)=media.Value;
            // Unknown/active document formats are downloads, never same-origin HTML.
            var inline=meta.ContentType.StartsWith("image/",StringComparison.Ordinal)||meta.ContentType.StartsWith("audio/",StringComparison.Ordinal)||meta.ContentType.StartsWith("video/",StringComparison.Ordinal);
            return Results.File(path,meta.ContentType,fileDownloadName:inline?null:meta.Name,enableRangeProcessing:true);
        });
        app.MapPost("/api/suite/models",async(HttpRequest request,CancellationToken ct)=>{
            using var doc=await JsonDocument.ParseAsync(request.Body,cancellationToken:ct);
            return Results.Json(await suite.GetModelsAsync(doc.RootElement,ct),Json);
        });
        app.MapPost("/api/suite/model-test",async(HttpRequest request,CancellationToken ct)=>{
            using var doc=await JsonDocument.ParseAsync(request.Body,cancellationToken:ct);
            return Results.Json(await suite.TestModelAsync(doc.RootElement,ct),Json);
        });
        app.MapPost("/api/suite/action", async (HttpRequest request, CancellationToken ct) =>
        {
            using var doc=await JsonDocument.ParseAsync(request.Body,cancellationToken:ct);
            var value=doc.RootElement;
            if(value.ValueKind!=JsonValueKind.Object || !value.TryGetProperty("command",out var command) || command.ValueKind!=JsonValueKind.String)
                throw new ArgumentException("请选择一体化操作。");
            if(value.TryGetProperty("component",out var c)&&c.ValueKind!=JsonValueKind.String)
                throw new ArgumentException("请选择有效的组件。");
            var component=c.ValueKind==JsonValueKind.String?c.GetString()!:"All";
            return Results.Json(await suite.ActAsync(command.GetString()!,component,ct),Json);
        });
        app.MapPost("/api/suite/configuration", async (HttpRequest request, CancellationToken ct) =>
        {
            using var doc=await JsonDocument.ParseAsync(request.Body,cancellationToken:ct);
            return Results.Json(await suite.ConfigureAsync(doc.RootElement,service.Social,ct),Json);
        });
        app.MapPost("/api/suite/open", async (HttpRequest request, CancellationToken ct) =>
        {
            using var doc=await JsonDocument.ParseAsync(request.Body,cancellationToken:ct);
            if(doc.RootElement.ValueKind!=JsonValueKind.Object || !doc.RootElement.TryGetProperty("component",out var component) || component.ValueKind!=JsonValueKind.String)
                throw new ArgumentException("请选择一个组件管理页。");
            return Results.Json(suite.Open(component.GetString()!),Json);
        });
        app.MapPost("/api/action", async (HttpRequest request, CancellationToken ct) =>
        {
            using var doc = await JsonDocument.ParseAsync(request.Body, cancellationToken: ct);
            if (doc.RootElement.ValueKind != JsonValueKind.Object || !doc.RootElement.TryGetProperty("action", out var a) || a.ValueKind != JsonValueKind.String) throw new ArgumentException("请选择一个动作。");
            return Results.Json(await service.ActAsync(a.GetString()!, ct), Json);
        });
        app.MapPost("/api/settings", async (HttpRequest request, CancellationToken ct) =>
        {
            using var doc = await JsonDocument.ParseAsync(request.Body, cancellationToken: ct);
            return Results.Json(await service.ConfigureAsync(doc.RootElement, ct), Json);
        });
        app.MapPost("/api/talk", async (HttpRequest request,CancellationToken ct) => {
            using var doc=await JsonDocument.ParseAsync(request.Body,cancellationToken:ct);
            if(doc.RootElement.ValueKind!=JsonValueKind.Object || !doc.RootElement.TryGetProperty("text",out var value) || value.ValueKind!=JsonValueKind.String)
                throw new ArgumentException("请输入一句话。");
            System.Text.Json.Nodes.JsonArray? attachments=null;
            if(doc.RootElement.TryGetProperty("attachments",out var media)){
                if(media.ValueKind!=JsonValueKind.Array)throw new ArgumentException("附件格式无效。");
                attachments=System.Text.Json.Nodes.JsonNode.Parse(media.GetRawText())!.AsArray();
            }
            return Results.Json(await service.TalkAsync(value.GetString()!,ct,attachments),Json);
        });
        app.MapGet("/api/social/state",(HttpRequest req)=>Results.Json(service.Social.State(req.Query["scope"].FirstOrDefault()??SocialEngine.Owner),Json));
        app.MapGet("/api/social/qq/token",()=>Results.Json(service.Social.QqToken(),Json));
        app.MapPost("/api/social/qq/token",async(HttpRequest req,CancellationToken ct)=>{
            using var doc=await JsonDocument.ParseAsync(req.Body,cancellationToken:ct);
            try{return Results.Json(service.Social.SetQqToken(doc.RootElement),Json);}
            catch(QqCredentialException e){return Results.Json(new{error=e.Message},statusCode:422);}
        });
        app.MapPost("/api/social/qq/reconnect",()=>Results.Json(service.Social.ReconnectQq(),Json));
        app.MapGet("/api/providers",()=>Results.Json(service.Social.Providers(),Json));
        app.MapPost("/api/providers/import",async(CancellationToken ct)=>Results.Json(await service.Social.ImportProvidersAsync(ct),Json));
        app.MapPost("/api/providers/clear",()=>Results.Json(service.Social.ClearProviders(),Json));
        app.MapPost("/api/providers/select",(ProviderChoice p)=>Results.Json(service.Social.SelectProvider(p.Key),Json));
        app.MapPost("/api/providers/test",async(ModelChoice m,CancellationToken ct)=>Results.Json(await service.Social.TestProviderAsync(m.Model,ct),Json));
        app.MapGet("/api/startup",()=>Results.Json(LoginStartup.State(),Json));
        app.MapPost("/api/startup",async(HttpRequest req,CancellationToken ct)=>{
            using var doc=await JsonDocument.ParseAsync(req.Body,cancellationToken:ct);
            if(doc.RootElement.ValueKind!=JsonValueKind.Object || !doc.RootElement.TryGetProperty("enabled",out var value) ||
                value.ValueKind is not (JsonValueKind.True or JsonValueKind.False))throw new ArgumentException("请选择启用或关闭登录启动。");
            try{return Results.Json(LoginStartup.Set(value.GetBoolean()),Json);}
            catch(Exception e) when(e is System.Runtime.InteropServices.COMException or IOException or UnauthorizedAccessException or System.Security.SecurityException){
                return Results.Json(new{error="无法更改当前用户的开机自启动项，请检查启动文件夹权限或 Windows Script Host 后重试。"},statusCode:422);
            }
        });
        app.MapPost("/api/social/models/refresh",async(CancellationToken ct)=>{
            try{
                var (count,catalog)=await service.Social.RefreshModelsAsync(ct);
                return Results.Json(new{count,model=catalog},Json);
            }catch(InvalidDataException e){return Results.Json(new{error=e.Message},statusCode:502);}
            catch(OperationCanceledException) when(!ct.IsCancellationRequested){return Results.Json(new{error="获取模型列表超时。"},statusCode:504);}
            catch(Exception e) when(e is HttpRequestException or IOException or JsonException or UnauthorizedAccessException or FormatException or InvalidOperationException)
            {return Results.Json(new{error="无法读取本机代理的模型目录。"},statusCode:502);}
        });
        app.MapPost("/api/voice-input",(CancellationToken ct)=>VoiceInput.ListenAsync(ct));
        app.MapPost("/api/desktop/open",()=>DesktopLauncher.Open()?Results.Ok(new{opened=true}):Results.UnprocessableEntity(new{error="本机尚未安装 Q-PET 桌面分身。"}));
        app.MapGet("/api/social/bubble",()=>Results.Text(JsonSerializer.Serialize(service.Social.Bubble(),Json),"application/json"));
        app.MapPost("/api/social/settings",async(HttpRequest req,CancellationToken ct)=>{
            using var doc=await JsonDocument.ParseAsync(req.Body,cancellationToken:ct);service.Social.Configure(doc.RootElement);return Results.Json(service.Social.State(),Json);
        });
        app.MapPost("/api/social/forget",async(HttpRequest req,CancellationToken ct)=>{
            using var doc=await JsonDocument.ParseAsync(req.Body,cancellationToken:ct);
            if(doc.RootElement.ValueKind!=JsonValueKind.Object||!doc.RootElement.TryGetProperty("id",out var id)||id.ValueKind!=JsonValueKind.String)throw new ArgumentException("请选择一条当前记忆。");
            string? scope=doc.RootElement.TryGetProperty("scope",out var sc)&&sc.ValueKind==JsonValueKind.String?sc.GetString():null;
            service.Social.Forget(id.GetString()!,scope);return Results.Json(service.Social.State(scope??SocialEngine.Owner),Json);
        });
        app.MapPost("/api/social/preview",()=>Results.Json(service.Social.Preview(),Json));
        app.MapPost("/api/social/simulate",async(HttpRequest req,CancellationToken ct)=>{
            using var doc=await JsonDocument.ParseAsync(req.Body,cancellationToken:ct);var obj=doc.RootElement;
            if(obj.ValueKind!=JsonValueKind.Object || !obj.TryGetProperty("text",out var t)||t.ValueKind!=JsonValueKind.String||t.GetString() is not {Length:>0 and <=500} text) throw new ArgumentException("模拟消息须为 1 至 500 个字符。");
            bool Flag(string key)=>obj.TryGetProperty(key,out var v)&&v.ValueKind==JsonValueKind.True;
            return Results.Json(await service.Social.SimulateAsync(text,Flag("addressed"),Flag("quoteOther"),ct),Json);
        });
        var assets = new Dictionary<string, string>(StringComparer.Ordinal)
        {
            ["desktop.html"]="text/html; charset=utf-8", ["desktop.mjs"]="text/javascript", ["desktop.css"]="text/css", ["social.mjs"]="text/javascript", ["social.css"]="text/css",
            ["index.html"] = "text/html; charset=utf-8",
            ["style.css"] = "text/css; charset=utf-8",
            ["app.mjs"] = "text/javascript",
            ["renderer.mjs"] = "text/javascript",
            ["hd-stage.mjs"] = "text/javascript",
            ["motion-mesh.mjs"] = "text/javascript",["warp-canvas.mjs"]="text/javascript",
            ["task-cards.mjs"] = "text/javascript",
            ["hit-test.mjs"] = "text/javascript",
            ["provider-ui.mjs"] = "text/javascript",
            ["suite.mjs"] = "text/javascript", ["suite.css"] = "text/css", ["media-view.mjs"] = "text/javascript",
            ["maintenance-notice.mjs"] = "text/javascript",
            ["assets/spritesheet.webp"] = "image/webp",
            ["assets/gestures.webp"] = "image/webp",
            ["vendor/pixi.min.js"] = "text/javascript",
            ["vendor/cubism4.min.js"] = "text/javascript"
        };
        app.MapGet("/{**path}", (HttpContext ctx, string? path) =>
        {
            var key = string.IsNullOrEmpty(path) ? "index.html" : path;
            if(key=="desktop")key="desktop.html";
            if (assets.TryGetValue(key, out var type)) return Results.File(Path.Combine(AppDirectory, "www", key), type);
            if(key=="hd/poses.json")return Results.File(Path.Combine(AppDirectory,"hd","poses.json"),"application/json");
            if(key=="hd/motion.json")return Results.File(Path.Combine(AppDirectory,"hd","motion.json"),"application/json");
            if(key=="hd/motion-grid.bin")return Results.File(Path.Combine(AppDirectory,"hd","motion-grid.bin"),"application/octet-stream");
            if(System.Text.RegularExpressions.Regex.IsMatch(key,@"\Ahd/gpu/(s-(10|[0-9])-[0-7]|g-[0-7]-[0-3])\.dds\z")){
                var packed=Path.Combine(AppDirectory,key+".gz");if(!File.Exists(packed))return Results.NotFound();
                ctx.Response.Headers.ContentEncoding="gzip";
                return Results.File(packed,"application/octet-stream");
            }
            if(System.Text.RegularExpressions.Regex.IsMatch(key,@"\Ahd/(384|960|1920|3840)/(s-(10|[0-9])-[0-7]|g-[0-7]-[0-3])\.webp\z",System.Text.RegularExpressions.RegexOptions.CultureInvariant)){
                var file=Path.Combine(AppDirectory,key);
                return File.Exists(file)?Results.File(file,"image/webp"):Results.NotFound();
            }
            var route = "/" + key;
            if (models.Package?.Resources.TryGetValue(route, out var resource) == true)
            {
                var stream = resource.Open();
                if (route == QPet.Core.CubismPackage.CoreRoute && !models.VerifyCore(stream)) { stream.Dispose(); return Results.NotFound(); }
                return Results.File(stream, resource.ContentType);
            }
            return Results.NotFound();
        });
        await app.StartAsync();
        var addresses = app.Services.GetRequiredService<IServer>().Features.Get<IServerAddressesFeature>()!.Addresses;
        var url = addresses.Single().TrimEnd('/') + "/";
        var ct = app.Lifetime.ApplicationStopping;
        var announcement = AnnounceAsync(url, app.Lifetime);
        try
        {
            await SyncBridgeAsync(ct);
            suite.TickMaintenance(ct);
            using var timer = new PeriodicTimer(TimeSpan.FromSeconds(2));
            while (await timer.WaitForNextTickAsync(ct))
            {
                if (!service.Social.RequiresResidency && Stopwatch.GetElapsedTime(Interlocked.Read(ref lastRequest)) > TimeSpan.FromMinutes(15)) break;
                models.Refresh(); await service.TickAsync(ct);
                await service.Social.TickAsync(DateTimeOffset.UtcNow,ct);
                await SyncBridgeAsync(ct);
                suite.TickMaintenance(ct);
                if (announcement.IsFaulted) await announcement;
            }
        }
        catch (OperationCanceledException) when (ct.IsCancellationRequested) { }
        finally { if(bridgeHost is not null)await bridgeHost.DisposeAsync();await app.StopAsync(); try { await announcement; } catch (OperationCanceledException) when (ct.IsCancellationRequested) { } }
    }

    private static async Task RequireEmptyMaintenanceRequest(HttpRequest request, CancellationToken ct)
    {
        using var body = await JsonDocument.ParseAsync(request.Body, cancellationToken: ct);
        if (body.RootElement.ValueKind != JsonValueKind.Object || body.RootElement.EnumerateObject().Any())
            throw new ArgumentException("此维护操作不接受自定义路径、仓库或命令，请使用页面按钮。");
    }

    private static async Task McpAsync()
    {
        string? line;
        while ((line = await Console.In.ReadLineAsync()) is not null)
        {
            JsonElement? id = null; object answer;
            try
            {
                using var doc = JsonDocument.Parse(line); var msg = doc.RootElement;
                if (msg.ValueKind != JsonValueKind.Object || !msg.TryGetProperty("id", out var rid)) continue;
                id = rid.Clone(); var method = msg.GetProperty("method").GetString(); msg.TryGetProperty("params", out var args);
                object? result = method switch
                {
                    "initialize" => new { protocolVersion = args.ValueKind == JsonValueKind.Object && args.TryGetProperty("protocolVersion", out var ver) && ver.GetString() is "2024-11-05" or "2025-03-26" or "2025-06-18" or "2025-11-25" ? ver.GetString() : "2025-11-25", capabilities = new { tools = new { } }, serverInfo = new { name = "q-pet", version = "1.1.0" } },
                    "ping" => new { },
                    "tools/list" => new { tools = new[]{Tool("open_q_pet","打开本机 Q-PET 面板。将返回的回环地址打开在当前聊天的 Codex 浏览器。"),Tool("open_q_pet_desktop","在用户要求时显示本机安装的 Q-PET Electron 桌面分身。")}},
                    "tools/call" when args.ValueKind == JsonValueKind.Object && args.TryGetProperty("name", out var n) && n.GetString() == "open_q_pet" => new { content = new[] { new { type = "text", text = await OpenAsync() } } },
                    "tools/call" when args.ValueKind==JsonValueKind.Object && args.TryGetProperty("name",out var dn) && dn.GetString()=="open_q_pet_desktop" => new{content=new[]{new{type="text",text=DesktopLauncher.Open()?"Q-PET 桌面分身已打开。":"请先安装桌面分身。"}}},
                    _ => null
                };
                answer = result is null ? new { jsonrpc = "2.0", id, error = new { code = -32601, message = "Unknown method or tool" } } : new { jsonrpc = "2.0", id, result };
            }
            catch (Exception ex) when (ex is IOException or TimeoutException or JsonException or KeyNotFoundException or InvalidOperationException)
            { answer = new { jsonrpc = "2.0", id, error = new { code = ex is JsonException ? -32700 : -32603, message = "Q-PET request could not be completed" } }; }
            await Console.Out.WriteLineAsync(JsonSerializer.Serialize(answer, Json)); await Console.Out.FlushAsync();
        }
    }
    private static object Tool(string name,string description)=>new{name,description,inputSchema=new{type="object",properties=new{},additionalProperties=false}};
}
