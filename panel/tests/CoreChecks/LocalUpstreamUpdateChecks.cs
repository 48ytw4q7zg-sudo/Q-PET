using System.Collections.Concurrent;
using System.Diagnostics;
using System.Text.Json;
using System.Text.Json.Nodes;
using QPet;

internal static class LocalUpstreamUpdateChecks
{
    internal static async Task RunAsync(string temporaryRoot, Action<bool, string> check)
    {
        var root = Path.Combine(temporaryRoot, "local-updates");
        var anchor = Path.Combine(root, "suite with spaces");
        var home = Path.Combine(root, "personal data");
        var repository = Path.Combine(root, "repository");
        var at = DateTimeOffset.Parse("2026-11-30T12:00:00Z");
        var sha = new string('a', 40);
        var planId = new string('b', 32);
        var planHash = new string('b', 64);
        var json = new JsonSerializerOptions(JsonSerializerDefaults.Web);
        void Write(string file, JsonObject value)
        {
            Directory.CreateDirectory(Path.GetDirectoryName(file)!);
            File.WriteAllText(file, value.ToJsonString());
        }
        JsonObject Installation(string actual, string? origin = null) => new()
        {
            ["schemaVersion"] = 1, ["sourceMode"] = "Vendor", ["root"] = actual, ["qpetHome"] = home, ["repository"] = repository,
            ["localUpdateRoot"] = origin,
            ["paths"] = new JsonObject { ["python"] = Path.Combine(actual, "runtime", "python", "python.exe") }
        };
        void Owner(string actual) => Write(Path.Combine(actual, "state", "owner.json"),
            new() { ["schemaVersion"] = 1, ["application"] = "Q-PET Suite" });
        JsonObject Plan(string actual, string mode = "stable") => new()
        {
            ["schemaVersion"] = 1, ["planId"] = planId, ["planHash"] = planHash, ["mode"] = mode,
            ["anchorRoot"] = actual, ["activeRoot"] = actual, ["qpetHome"] = home,
            ["createdAt"] = at.ToString("O"), ["expiresAt"] = at.AddHours(24).ToString("O"),
            ["candidateCommit"] = sha, ["scope"] = "upstream-components-and-controller", ["risk"] = "high",
            ["changes"] = new JsonArray(new JsonObject { ["path"] = "panel/example.cs", ["status"] = "modified" }),
            ["versions"] = new JsonArray(new[] { "llbot", "ntqq", "onebot11", "astrbot", "maibot", "maiOneBot" }.Select(id =>
                (JsonNode)new JsonObject { ["id"] = id, ["fromVersion"] = "1.0.0", ["toVersion"] = "1.0.1", ["fromCommit"] = sha, ["toCommit"] = sha }).ToArray()),
            ["validation"] = new JsonObject { ["commit"] = sha, ["runId"] = 105, ["url"] = "https://private.invalid/secret" }
        };
        void WritePlan(string actual) => Write(Path.Combine(actual, "updates", planId, "plan.json"), Plan(actual));
        var uninstalled = new LocalUpstreamUpdate(anchor, home, supportedPlatform: true);
        check(!uninstalled.Get().Available && !Directory.Exists(anchor) && !Directory.Exists(home),
            "reading updater state for an uninstalled suite creates no private directories or files");
        check(new LocalUpstreamUpdate(anchor, home, supportedPlatform: false).Get() is { Available: false, Running: false, Status: "unavailable" },
            "unsupported platforms return a fixed unavailable updater capability");
        Write(Path.Combine(anchor, "state", "install.json"), Installation(anchor));
        Owner(anchor);
        WritePlan(anchor);
        Directory.CreateDirectory(Path.Combine(repository, "tools"));
        File.WriteAllText(Path.Combine(repository, "tools", "Update-QPetSuite.ps1"), "# Fixture entry; never executed.");
        Directory.CreateDirectory(Path.Combine(repository, "tools", "upstream"));
        File.WriteAllText(Path.Combine(repository, "tools", "upstream", "local_update.py"), "PLAN_PROTOCOL = 1\n");
        Write(Path.Combine(anchor, "config", "suite.json"), new() { ["apiKey"] = "private-preserved-suite-key" });
        Write(Path.Combine(home, "settings.json"), new() { ["memory"] = "private-preserved-memory" });

        var workers = new ConcurrentDictionary<int, LocalUpstreamUpdate.WorkerState>();
        var starts = new ConcurrentQueue<ProcessStartInfo>();
        var nextPid = 5000;
        Task<LocalUpstreamUpdate.WorkerIdentity> Launch(ProcessStartInfo start)
        {
            starts.Enqueue(start);
            var pid = Interlocked.Increment(ref nextPid);
            workers[pid] = LocalUpstreamUpdate.WorkerState.Running;
            return Task.FromResult(new LocalUpstreamUpdate.WorkerIdentity(pid, at, start.FileName));
        }
        LocalUpstreamUpdate.WorkerState Inspect(LocalUpstreamUpdate.WorkerIdentity worker) =>
            workers.GetValueOrDefault(worker.Pid, LocalUpstreamUpdate.WorkerState.Gone);
        LocalUpstreamUpdate Controller() => new(anchor, home, Launch, Inspect, () => at, true);
        var controller = Controller();
        check(controller.Get() is { Available: true, Running: false, Status: "idle" },
            "an installed updater exposes its fixed capability without launching a process");
        using (var cancelled = new CancellationTokenSource())
        {
            cancelled.Cancel();
            var refused = false;
            try { await controller.ConfirmAsync(planId, planHash, false, cancelled.Token); } catch (OperationCanceledException) { refused = true; }
            check(refused && starts.IsEmpty && !File.Exists(Path.Combine(anchor, "state", "local-upstream-update-panel.json")),
                "cancellation before acceptance cannot create or launch an update job");
        }
        var began = await controller.ConfirmAsync(planId, planHash, false, CancellationToken.None);
        var launched = starts.Single();
        check(began is { Running: true, Action: "update", Status: "running" } && began.JobId.Length == 32 &&
            launched.UseShellExecute && !launched.RedirectStandardInput && !launched.RedirectStandardOutput && !launched.RedirectStandardError &&
            launched.WorkingDirectory == anchor && launched.ArgumentList.SequenceEqual(new[]
            {
                "-NoLogo", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File",
                Path.Combine(repository, "tools", "Update-QPetSuite.ps1"), "-Root", anchor, "-QPetHome", home, "-JobId", began.JobId, "-PlanId", planId, "-PlanHash", planHash
            }),
            "the updater launches one detached fixed script with structured installed bindings and no panel-owned output pipes");
        var duplicate = await Controller().ConfirmAsync(planId, planHash, false, CancellationToken.None);
        check(duplicate.JobId == began.JobId && starts.Count == 1 && Controller().Get().Running,
            "a fresh controller recovers the accepted process and duplicate starts never launch another worker");
        workers[nextPid] = LocalUpstreamUpdate.WorkerState.Gone;
        var handoff = Controller().Get();
        duplicate = await Controller().ConfirmAsync(planId, planHash, false, CancellationToken.None);
        check(handoff is { Running: true, Stage: "queued" } && duplicate.JobId == began.JobId && starts.Count == 1,
            "an early launcher exit has a bounded handoff grace that cannot accept a duplicate before the supervisor report arrives");
        check(new LocalUpstreamUpdate(anchor, home, Launch, Inspect, () => at.AddSeconds(31), true).Get() is { Running: false, Status: "interrupted" },
            "a missing supervisor report after the startup grace remains interrupted rather than claiming success");
        workers[nextPid] = LocalUpstreamUpdate.WorkerState.Running;
        var busy = false;
        try { controller.AssertIdle(); } catch (SuiteOperationException) { busy = true; }
        check(busy, "a running update blocks configuration and component lifecycle changes");

        var reportFile = Path.Combine(anchor, "state", "local-upstream-update.json");
        JsonObject Report(LocalUpstreamUpdate.Snapshot job, string status, string stage) => new()
        {
            ["schemaVersion"] = 1, ["jobId"] = job.JobId, ["action"] = job.Action, ["status"] = status, ["stage"] = stage,
            ["startedAt"] = job.StartedAt?.ToString("O"), ["updatedAt"] = at.ToString("O"),
            ["fromCommit"] = sha, ["toCommit"] = new string('b', 40),
            ["message"] = "private-worker-message", ["rawError"] = "private-worker-error",
            ["provider"] = new JsonObject { ["apiKey"] = "private-provider-secret" }
        };
        var runningReport = Report(began, "running", "building");
        Write(reportFile, runningReport);
        var building = Controller().Get();
        var exposed = JsonSerializer.Serialize(building, json);
        check(building is { Running: true, Stage: "building" } && !exposed.Contains("private-") &&
            !exposed.Contains(repository) && !exposed.Contains(home) && building.FromCommit == sha,
            "live progress comes from the matching worker report through an allowlist without raw messages, logs, paths or credentials");
        workers[nextPid] = LocalUpstreamUpdate.WorkerState.Gone;
        runningReport["workerPid"] = 6001; runningReport["workerStartedAt"] = at.ToString("O");
        runningReport["deadlineAt"] = at.AddHours(2).ToString("O");
        workers[6001] = LocalUpstreamUpdate.WorkerState.Running;
        Write(reportFile, runningReport);
        check(Controller().Get() is { Running: true, Stage: "building" } && starts.Count == 1,
            "the detached bound Python supervisor remains authoritative after its PowerShell launcher exits");
        workers[6001] = LocalUpstreamUpdate.WorkerState.Gone;
        check(Controller().Get() is { Running: false, Status: "interrupted" } && starts.Count == 1,
            "an exited worker without terminal evidence is interrupted even if its process could have exited successfully");
        var incomplete = Report(began, "completed", "done");
        incomplete["activated"] = true;
        Write(reportFile, incomplete);
        check(controller.Get().Status == "interrupted", "a completed label without verified health cannot claim an applied update");
        incomplete["healthVerified"] = true;
        incomplete["finishedAt"] = at.ToString("O");
        incomplete["rollbackAvailable"] = true;
        incomplete["dataPolicy"] = "preserve-current-data";
        Write(reportFile, incomplete);
        check(Controller().Get() is { Running: false, Status: "completed", RollbackAvailable: true, DataPolicy: "preserve-current-data" },
            "activation and health evidence survive panel restart and enable the explicit rollback hook");
        var rollback = await controller.RollbackAsync(CancellationToken.None);
        check(rollback.Action == "rollback" && starts.Count == 2 && starts.Last().ArgumentList.Last() == "-Rollback",
            "rollback uses the same fixed entry and an explicit switch without accepting a path or command");
        var rollbackReport = Report(rollback, "rolled_back", "done");
        rollbackReport["activated"] = true; rollbackReport["healthVerified"] = true;
        rollbackReport["dataPolicy"] = "previous-generation-snapshot"; rollbackReport["retainedNewerData"] = true;
        rollbackReport["finishedAt"] = at.ToString("O");
        workers[nextPid] = LocalUpstreamUpdate.WorkerState.Gone;
        Write(reportFile, rollbackReport);
        check(Controller().Get() is { Status: "rolled_back", Running: false, DataPolicy: "previous-generation-snapshot", RetainedNewerData: true },
            "rollback reports the restored data snapshot and retained newer data without implying they were merged");
        var again = await controller.ConfirmAsync(planId, planHash, false, CancellationToken.None);
        var conflict = Report(again, "conflict", "preparing");
        conflict["conflicts"] = new JsonArray("vendor/maibot/src/example.py", "../private/token", "/private/token",
            "C:\\private\\token", "panel/example.cs", "config/private-provider-secret.json");
        workers[nextPid] = LocalUpstreamUpdate.WorkerState.Gone;
        Write(reportFile, conflict);
        var conflicted = Controller().Get();
        check(conflicted.Status == "conflict" && conflicted.Conflicts.SequenceEqual(new[] { "vendor/maibot/src/example.py", "panel/example.cs" }),
            "source conflicts remain explicit while absolute, escaping and private configuration paths are excluded");
        var noUpdates = Report(again, "no_updates", "done");
        Write(reportFile, noUpdates);
        check(controller.Get().Status == "interrupted", "no-updates requires proof that the worker completed the real check");
        noUpdates["checkVerified"] = true;
        Write(reportFile, noUpdates);
        check(controller.Get().Status == "no_updates", "a verified no-op update has a distinct terminal state");
        var newest = await controller.ConfirmAsync(planId, planHash, false, CancellationToken.None);
        workers[nextPid] = LocalUpstreamUpdate.WorkerState.Gone;
        workers[6001] = LocalUpstreamUpdate.WorkerState.Running;
        Write(reportFile, runningReport);
        var beforeReplay = starts.Count;
        var ownedEarlier = await Controller().ConfirmAsync(planId, planHash, false, CancellationToken.None);
        check(ownedEarlier.JobId == began.JobId && ownedEarlier.Running && starts.Count == beforeReplay,
            "an older report with a live bound supervisor takes precedence over a newer descriptor and cannot unlock another update");
        workers[6001] = LocalUpstreamUpdate.WorkerState.Gone;
        workers[nextPid] = LocalUpstreamUpdate.WorkerState.Running;
        Write(reportFile, incomplete);
        check(controller.Get().JobId == newest.JobId && controller.Get().Status == "running",
            "a previous job's successful report cannot complete a newer update");
        var deadline = at.AddSeconds(7201);
        var expired = new LocalUpstreamUpdate(anchor, home, Launch, Inspect, () => deadline, true).Get();
        check(expired is { Running: true, Status: "interrupted", ErrorCode: "timeout" },
            "an overdue live worker is marked for recovery and still blocks a second mutation");
        workers[nextPid] = LocalUpstreamUpdate.WorkerState.Gone;
        File.WriteAllText(reportFile, "{\"private-broken\":");
        var damaged = controller.Get();
        check(damaged.ErrorCode == "state_invalid" && !JsonSerializer.Serialize(damaged, json).Contains("private-broken"),
            "malformed worker reports never expose their contents or create a false completion");
        foreach (var malformed in new[] { "[]", "{}", new string('x', 8 * 1024 * 1024 + 1) })
        {
            File.WriteAllText(reportFile, malformed);
            check(controller.Get().ErrorCode == "state_invalid",
                "non-object, incomplete or oversized report metadata yields a fixed diagnostic");
        }
        var jobFile = Path.Combine(anchor, "state", "local-upstream-update-panel.json");
        var retainedJob = File.ReadAllText(jobFile);
        File.WriteAllText(jobFile, "[]");
        check(controller.Get() is { Status: "interrupted", ErrorCode: "state_invalid" },
            "invalid persisted job shapes fail closed without being overwritten during reads");
        File.WriteAllText(jobFile, retainedJob);
        var config = File.ReadAllText(Path.Combine(anchor, "config", "suite.json"));
        var settings = File.ReadAllText(Path.Combine(home, "settings.json"));
        check(config.Contains("private-preserved-suite-key") && settings.Contains("private-preserved-memory"),
            "the controller never rewrites personal suite configuration or Q-PET settings");

        var generation = new string('c', 32);
        var active = Path.Combine(anchor, "updates", generation, "suite");
        Write(Path.Combine(active, "state", "install.json"), Installation(active, anchor));
        Owner(active);
        Write(Path.Combine(active, "state", "local-upstream-owner.json"), new()
        { ["schemaVersion"] = 1, ["anchorRoot"] = anchor, ["generation"] = generation });
        var pointerFile = Path.Combine(anchor, "state", "local-upstream-active.json");
        var pointer = new JsonObject
        {
            ["schemaVersion"] = 1, ["anchorRoot"] = anchor, ["activeRoot"] = active, ["previousRoot"] = anchor,
            ["qpetHome"] = home, ["generation"] = generation, ["activatedAt"] = at.ToString("O"), ["sourceCommit"] = sha
        };
        Write(pointerFile, pointer);
        check(LocalUpstreamUpdate.ResolveAnchor(active) == anchor && LocalUpstreamUpdate.ResolveActive(anchor) == active &&
            new LocalUpstreamUpdate(active, home, Launch, Inspect, () => at, true).Get().JobId == newest.JobId,
            "a proven generation resolves to the stable anchor and recovers the same update report and job");
        var secondGeneration = new string('e', 32);
        var nextActive = Path.Combine(anchor, "updates", secondGeneration, "suite");
        Write(Path.Combine(nextActive, "state", "install.json"), Installation(nextActive, anchor));
        Owner(nextActive);
        Write(Path.Combine(nextActive, "state", "local-upstream-owner.json"), new()
        { ["schemaVersion"] = 1, ["anchorRoot"] = anchor, ["generation"] = secondGeneration });
        var secondPointer = (JsonObject)pointer.DeepClone();
        secondPointer["activeRoot"] = nextActive; secondPointer["previousRoot"] = active; secondPointer["generation"] = secondGeneration;
        Write(pointerFile, secondPointer);
        var supervisor = Report(newest, "running", "verifying");
        supervisor["workerPid"] = 6100; supervisor["workerStartedAt"] = at.ToString("O");
        supervisor["deadlineAt"] = at.AddHours(2).ToString("O");
        Write(reportFile, supervisor);
        LocalUpstreamUpdate.WorkerState OldGenerationWorker(LocalUpstreamUpdate.WorkerIdentity worker) =>
            worker.Pid == 6100 && worker.Executable == Path.Combine(active, "runtime", "python", "python.exe")
                ? LocalUpstreamUpdate.WorkerState.Running : LocalUpstreamUpdate.WorkerState.Gone;
        var switched = new LocalUpstreamUpdate(anchor, home, Launch, OldGenerationWorker, () => at, true);
        check(switched.Get() is { Running: true, Stage: "verifying" },
            "after a second activation the validated previous generation still owns its live supervisor interpreter");
        File.Delete(pointerFile);
        supervisor["fromGeneration"] = generation;
        Write(reportFile, supervisor);
        check(switched.Get().Running,
            "rollback to the initial anchor still observes the retained generation's supervisor after removing the activation pointer");
        supervisor["fromGeneration"] = "../unowned";
        Write(reportFile, supervisor);
        check(!switched.Get().Running,
            "a reported generation cannot add an escaping or unowned supervisor image");
        Write(pointerFile, pointer);
        foreach (var bad in new[]
        {
            ("activeRoot", Path.Combine(root, "outside")),
            ("anchorRoot", Path.Combine(root, "other")),
            ("generation", "../escaped"),
            ("qpetHome", Path.Combine(root, "other-personal-data")),
            ("previousRoot", Path.Combine(root, "unowned-rollback")),
            ("sourceCommit", "private-secret")
        })
        {
            var altered = (JsonObject)pointer.DeepClone();
            altered[bad.Item1] = bad.Item2;
            Write(pointerFile, altered);
            var denied = false;
            try { LocalUpstreamUpdate.ResolveActive(anchor); } catch (SuiteOperationException error) { denied = !error.Message.Contains(bad.Item2); }
            check(denied, "active generation resolution refuses a mismatched or unowned " + bad.Item1);
        }
        Write(pointerFile, pointer);
        Write(Path.Combine(active, "state", "local-upstream-owner.json"), new()
        { ["schemaVersion"] = 1, ["anchorRoot"] = anchor, ["generation"] = new string('d', 32) });
        var ownerDenied = false;
        try { LocalUpstreamUpdate.ResolveActive(anchor); } catch (SuiteOperationException) { ownerDenied = true; }
        check(ownerDenied, "a generation path needs its own matching ownership marker before activation can be trusted");
        File.Delete(pointerFile);
        File.WriteAllText(Path.Combine(anchor, "state", "relocation-pending.json"), "{}");
        check(!controller.Get().Available, "an interrupted relocation blocks local update execution with a fixed error");
        File.Delete(Path.Combine(anchor, "state", "relocation-pending.json"));
        using (var process = Process.GetCurrentProcess())
        {
            var reused = new LocalUpstreamUpdate.WorkerIdentity(process.Id, process.StartTime.ToUniversalTime().AddSeconds(-1), Environment.ProcessPath!);
            check(LocalUpstreamUpdate.InspectWorker(reused) == LocalUpstreamUpdate.WorkerState.Gone,
                "the real process probe rejects a PID whose start time differs without signaling that process");
            var wrongImage = reused with { StartedAt = process.StartTime.ToUniversalTime(), Executable = Path.Combine(root, "unowned.exe") };
            check(LocalUpstreamUpdate.InspectWorker(wrongImage) == LocalUpstreamUpdate.WorkerState.Gone,
                "the real process probe also rejects the wrong executable image for a matching PID and creation time");
        }

        var concurrentAnchor = Path.Combine(root, "concurrent");
        Write(Path.Combine(concurrentAnchor, "state", "install.json"), Installation(concurrentAnchor));
        Owner(concurrentAnchor);
        WritePlan(concurrentAnchor);
        var entered = new TaskCompletionSource(TaskCreationOptions.RunContinuationsAsynchronously);
        var release = new TaskCompletionSource<LocalUpstreamUpdate.WorkerIdentity>(TaskCreationOptions.RunContinuationsAsynchronously);
        var concurrentStarts = 0;
        async Task<LocalUpstreamUpdate.WorkerIdentity> SlowLaunch(ProcessStartInfo start)
        {
            Interlocked.Increment(ref concurrentStarts);
            entered.TrySetResult();
            return await release.Task;
        }
        var alive = true;
        LocalUpstreamUpdate ConcurrentController() => new(concurrentAnchor, home, SlowLaunch,
            _ => alive ? LocalUpstreamUpdate.WorkerState.Running : LocalUpstreamUpdate.WorkerState.Gone, () => at, true);
        using var browser = new CancellationTokenSource();
        var accepted = ConcurrentController().ConfirmAsync(planId, planHash, false, browser.Token);
        await entered.Task.WaitAsync(TimeSpan.FromSeconds(3));
        var pending = await ConcurrentController().ConfirmAsync(planId, planHash, false, CancellationToken.None);
        browser.Cancel();
        release.SetResult(new(7001, at, "fixed-worker-fixture"));
        var acceptedResult = await accepted.WaitAsync(TimeSpan.FromSeconds(3));
        check(concurrentStarts == 1 && pending.JobId == acceptedResult.JobId && acceptedResult.Running,
            "cross-controller concurrent starts share the durable accepted job and a later browser cancellation cannot abort it");
        alive = false;
        var failedLauncher = new LocalUpstreamUpdate(concurrentAnchor, home,
            _ => throw new IOException("private-launch-failure"), _ => LocalUpstreamUpdate.WorkerState.Gone, () => at.AddSeconds(31), true);
        var failed = await failedLauncher.ConfirmAsync(planId, planHash, false, CancellationToken.None);
        check(failed is { Status: "failed", Running: false, ErrorCode: "launch_failed" } &&
            !JsonSerializer.Serialize(failed, json).Contains("private-launch-failure"),
            "launcher failures are durable fixed diagnostics and never expose private exception text");

        var previewAnchor = Path.Combine(root, "preview");
        Write(Path.Combine(previewAnchor, "state", "install.json"), Installation(previewAnchor));
        Owner(previewAnchor);
        var previewLaunches = new List<ProcessStartInfo>();
        var previewClock = at;
        var previewController = new LocalUpstreamUpdate(previewAnchor, home, start =>
        {
            previewLaunches.Add(start);
            return Task.FromResult(new LocalUpstreamUpdate.WorkerIdentity(8001, previewClock, start.FileName));
        }, _ => LocalUpstreamUpdate.WorkerState.Gone, () => previewClock, true);
        foreach (var mode in new[] { "nightly", "stable; command" })
        {
            var denied = false;
            try { await previewController.PreviewAsync(mode, CancellationToken.None); } catch (SuiteOperationException) { denied = true; }
            check(denied && previewLaunches.Count == 0, "an invalid preview channel never launches an updater");
        }
        var missingPreview = false;
        try { await previewController.ConfirmAsync(planId, planHash, false, CancellationToken.None); }
        catch (SuiteOperationException) { missingPreview = true; }
        check(missingPreview && previewLaunches.Count == 0, "applying without a saved preview never launches a worker");
        var previewJob = await previewController.PreviewAsync("stable", CancellationToken.None);
        check(previewJob.Action == "preview" && previewLaunches.Single().ArgumentList.TakeLast(3).SequenceEqual(new[] { "-Preview", "-Mode", "stable" }),
            "the first button launches only the default stable preview command");
        var previewReport = Report(previewJob, "preview_ready", "done");
        previewReport["checkVerified"] = true;
        previewReport["preview"] = Plan(previewAnchor);
        previewReport["private"] = "private-token-never-echo";
        var previewReportPath = Path.Combine(previewAnchor, "state", "local-upstream-update.json");
        Write(previewReportPath, previewReport);
        var previewState = previewController.Get();
        var exposedPreview = JsonSerializer.Serialize(previewState, json);
        check(previewState is { Running: false, Status: "preview_ready", Preview.Mode: "stable" } &&
            previewState.Preview.Changes.Single().Path == "panel/example.cs" && previewState.Preview.Versions.Length == 6 &&
            previewState.Preview.ValidationUrl == "https://github.com/48ytw4q7zg-sudo/Q-PET/actions/runs/105" &&
            !exposedPreview.Contains("private") && !exposedPreview.Contains(previewAnchor) && !exposedPreview.Contains(home),
            "preview exposes the bound versions and source files but never raw metadata, arbitrary URLs or private directories");
        var protocolWorker = Path.Combine(repository, "tools", "upstream", "local_update.py");
        foreach (var wholeMode in new[] { "whole", "whole-release" })
        {
            var protocolAnchor = Path.Combine(root, "component-only-controller-" + wholeMode);
            Write(Path.Combine(protocolAnchor, "state", "install.json"), Installation(protocolAnchor));
            Owner(protocolAnchor);
            var protocolStarts = 0;
            var protocolController = new LocalUpstreamUpdate(protocolAnchor, home, start =>
            {
                protocolStarts++;
                return Task.FromResult(new LocalUpstreamUpdate.WorkerIdentity(8101, at, start.FileName));
            }, _ => LocalUpstreamUpdate.WorkerState.Gone, () => at, true);
            var denied = false;
            try { await protocolController.PreviewAsync(wholeMode, CancellationToken.None); }
            catch (SuiteOperationException) { denied = true; }
            check(denied && protocolStarts == 0,
                wholeMode + " preview refuses a component-only controller before launching it");
        }
        File.WriteAllText(protocolWorker, "PLAN_PROTOCOL = 1\nWHOLE_SUITE_PROTOCOL = 1\n");
        var wholeAnchor = Path.Combine(root, "whole-preview");
        Write(Path.Combine(wholeAnchor, "state", "install.json"), Installation(wholeAnchor));
        Owner(wholeAnchor);
        var wholeStarts = new List<ProcessStartInfo>();
        var wholeController = new LocalUpstreamUpdate(wholeAnchor, home, start =>
        {
            wholeStarts.Add(start);
            return Task.FromResult(new LocalUpstreamUpdate.WorkerIdentity(8101, at, start.FileName));
        }, _ => LocalUpstreamUpdate.WorkerState.Gone, () => at, true);
        var wholeJob = await wholeController.PreviewAsync("whole-release", CancellationToken.None);
        check(wholeStarts.Single().ArgumentList.TakeLast(3).SequenceEqual(new[] { "-Preview", "-Mode", "whole-release" }),
            "whole-suite selection only launches the shared preview worker");
        var wholePlan = Plan(wholeAnchor, "whole-release");
        wholePlan["scope"] = "qpet-program-and-upstream-components";
        var wholeTag = "q-pet-suite-2026.11.30-aaaaaaa";
        var wholeName = $"Q-PET-Suite-{wholeTag}-Windows-x64.zip";
        wholePlan["release"] = new JsonObject { ["tag"] = wholeTag, ["name"] = wholeName, ["commit"] = sha,
            ["url"] = $"https://github.com/48ytw4q7zg-sudo/Q-PET/releases/download/{wholeTag}/{wholeName}",
            ["size"] = 100L, ["sha256"] = new string('f', 64), ["private"] = "private-release-field" };
        var wholeReport = Report(wholeJob, "preview_ready", "done");
        wholeReport["checkVerified"] = true;
        wholeReport["preview"] = wholePlan.DeepClone();
        Write(Path.Combine(wholeAnchor, "state", "local-upstream-update.json"), wholeReport);
        var wholePreview = wholeController.Get();
        check(wholePreview.Preview is { Mode: "whole-release", Scope: "qpet-program-and-upstream-components", Release.Tag: "q-pet-suite-2026.11.30-aaaaaaa" } &&
            !JsonSerializer.Serialize(wholePreview, json).Contains("private-"),
            "whole preview exposes exact scope, published tag and bounded asset proof through the same private-field allowlist");
        var wholePath = Path.Combine(wholeAnchor, "updates", planId, "plan.json");
        wholePlan["scope"] = "upstream-components-and-controller";
        Write(wholePath, wholePlan);
        var wholeDenied = false;
        try { await wholeController.ConfirmAsync(planId, planHash, false, CancellationToken.None); }
        catch (SuiteOperationException) { wholeDenied = true; }
        check(wholeDenied && wholeStarts.Count == 1, "whole confirmation refuses a plan that omits the program replacement scope");
        wholePlan["scope"] = "qpet-program-and-upstream-components";
        Write(wholePath, wholePlan);
        File.WriteAllText(protocolWorker, "PLAN_PROTOCOL = 1\n");
        var wholeProtocolDenied = false;
        try { await wholeController.ConfirmAsync(planId, planHash, false, CancellationToken.None); }
        catch (SuiteOperationException) { wholeProtocolDenied = true; }
        check(wholeProtocolDenied && wholeStarts.Count == 1,
            "whole confirmation rechecks controller capability after its successful preview");
        var wholeRetainedTools = Path.Combine(wholeAnchor, "control", "tools");
        Directory.CreateDirectory(Path.Combine(wholeRetainedTools, "upstream"));
        var wholeRetainedScript = Path.Combine(wholeRetainedTools, "Update-QPetSuite.ps1");
        var wholeRetainedWorker = Path.Combine(wholeRetainedTools, "upstream", "local_update.py");
        File.WriteAllText(wholeRetainedScript, "# Retained whole controller fixture; never executed.");
        File.WriteAllText(wholeRetainedWorker, "PLAN_PROTOCOL = 1\nWHOLE_SUITE_PROTOCOL = 2\n");
        wholeProtocolDenied = false;
        try { await wholeController.ConfirmAsync(planId, planHash, false, CancellationToken.None); }
        catch (SuiteOperationException) { wholeProtocolDenied = true; }
        check(wholeProtocolDenied && wholeStarts.Count == 1,
            "whole confirmation refuses an unsupported retained controller protocol version");
        File.WriteAllText(wholeRetainedWorker, "PLAN_PROTOCOL = 1\nWHOLE_SUITE_PROTOCOL = 1\n");
        await wholeController.ConfirmAsync(planId, planHash, false, CancellationToken.None);
        check(wholeStarts.Count == 2 && wholeStarts.Last().ArgumentList.TakeLast(4).SequenceEqual(new[] { "-PlanId", planId, "-PlanHash", planHash }) &&
            !wholeStarts.Last().ArgumentList.Contains("-WholeSuite"),
            "whole replacement reaches execution only as the same immutable confirmed plan, without a direct whole-update switch");
        check(wholeStarts.Last().ArgumentList.Contains(wholeRetainedScript) &&
            !wholeStarts.Last().ArgumentList.Contains(Path.Combine(repository, "tools", "Update-QPetSuite.ps1")),
            "whole confirmation selects a compatible retained controller over component-only historical source");
        File.WriteAllText(protocolWorker, "PLAN_PROTOCOL = 1\nWHOLE_SUITE_PROTOCOL = 1\n");
        var advancedPlan = Plan(previewAnchor, "advanced");
        var planPath = Path.Combine(previewAnchor, "updates", planId, "plan.json");
        Write(planPath, advancedPlan);
        var extraConfirmation = false;
        try { await previewController.ConfirmAsync(planId, planHash, false, CancellationToken.None); }
        catch (SuiteOperationException) { extraConfirmation = true; }
        check(extraConfirmation && previewLaunches.Count == 1, "advanced source builds require the separate explicit confirmation");
        var wrongHash = false;
        try { await previewController.ConfirmAsync(planId, new string('c', 64), true, CancellationToken.None); }
        catch (SuiteOperationException) { wrongHash = true; }
        check(wrongHash && previewLaunches.Count == 1, "confirmation must refer to the reviewed plan hash");
        previewClock = at.AddDays(1);
        var expiredPlan = false;
        try { await previewController.ConfirmAsync(planId, planHash, true, CancellationToken.None); }
        catch (SuiteOperationException) { expiredPlan = true; }
        check(expiredPlan && previewLaunches.Count == 1, "an expired preview cannot launch a build");
        previewClock = at;
        var confirmed = await previewController.ConfirmAsync(planId, planHash, true, CancellationToken.None);
        check(confirmed.Action == "update" && previewLaunches.Count == 2 &&
            previewLaunches.Last().ArgumentList.TakeLast(5).SequenceEqual(new[] { "-PlanId", planId, "-PlanHash", planHash, "-ConfirmAdvanced" }),
            "only the reviewed plan and explicit advanced choice reach the fixed build entry point");
        var failedBeforePointer = Report(confirmed, "failed", "done");
        failedBeforePointer["errorCode"] = "rollback_failed";
        failedBeforePointer["recoveryRequired"] = true;
        failedBeforePointer["rollbackAvailable"] = false;
        Write(previewReportPath, failedBeforePointer);
        var recoveryJob = await previewController.RecoverAsync(CancellationToken.None);
        check(recoveryJob.Action == "recover" && previewLaunches.Count == 3 &&
            previewLaunches.Last().ArgumentList.Last() == "-RecoverPending" && !previewLaunches.Last().ArgumentList.Contains("-PlanId"),
            "a failed first switch can launch recovery without a rollback generation or a new update confirmation");
        var restoredReport = Report(recoveryJob, "recovered", "done");
        Write(previewReportPath, restoredReport);
        check(previewController.Get().Status == "interrupted", "a recovery label alone cannot unlock an unsettled transaction");
        restoredReport["recoveryVerified"] = true;
        Write(previewReportPath, restoredReport);
        check(previewController.Get() is { Status: "recovered", Running: false, RecoveryRequired: false },
            "verified journal recovery unlocks new previews without reporting a newly installed version");

        var legacyAnchor = Path.Combine(root, "historical-control");
        var legacyRepository = Path.Combine(root, "legacy-repository");
        var legacyInstall = Installation(legacyAnchor);
        legacyInstall["repository"] = legacyRepository;
        Write(Path.Combine(legacyAnchor, "state", "install.json"), legacyInstall);
        Owner(legacyAnchor);
        Directory.CreateDirectory(Path.Combine(legacyRepository, "tools", "upstream"));
        File.WriteAllText(Path.Combine(legacyRepository, "tools", "Update-QPetSuite.ps1"), "# Pre-preview entry; never executed.");
        File.WriteAllText(Path.Combine(legacyRepository, "tools", "upstream", "local_update.py"), "# No preview protocol.\n");
        var retainedTools = Path.Combine(legacyAnchor, "control", "tools");
        Directory.CreateDirectory(Path.Combine(retainedTools, "upstream"));
        File.WriteAllText(Path.Combine(retainedTools, "Update-QPetSuite.ps1"), "# Current retained entry; never executed.");
        File.WriteAllText(Path.Combine(retainedTools, "upstream", "local_update.py"), "PLAN_PROTOCOL = 1\n");
        ProcessStartInfo? compatibleLaunch = null;
        var compatible = new LocalUpstreamUpdate(legacyAnchor, home, start =>
        {
            compatibleLaunch = start;
            return Task.FromResult(new LocalUpstreamUpdate.WorkerIdentity(9001, at, start.FileName));
        }, _ => LocalUpstreamUpdate.WorkerState.Gone, () => at, true);
        await compatible.PreviewAsync("stable", CancellationToken.None);
        check(compatibleLaunch is not null && compatibleLaunch.ArgumentList.Contains(Path.Combine(retainedTools, "Update-QPetSuite.ps1")) &&
            !compatibleLaunch.ArgumentList.Contains(Path.Combine(legacyRepository, "tools", "Update-QPetSuite.ps1")),
            "after rollback to old source, preview uses a retained controller that supports the live panel protocol");
        File.Delete(Path.Combine(retainedTools, "upstream", "local_update.py"));
        check(compatible.Get() is { Available: false, ErrorCode: "updater_unsupported" },
            "when both historical and retained controllers are old, the UI requires installer repair instead of invoking an immediate legacy update");

        (LocalUpstreamUpdate Controller, List<ProcessStartInfo> Starts, string Anchor, string Journal,
            string SourceScript, string RetainedScript) MaintenanceFixture(string name, string action, string marker, bool retainedWhole)
        {
            var maintenanceAnchor = Path.Combine(root, "maintenance-" + name);
            var maintenanceRepository = Path.Combine(maintenanceAnchor, "repository");
            var currentGeneration = new string('d', 32);
            var previousGeneration = new string('e', 32);
            var nextGeneration = new string('f', 32);
            var maintenanceActive = action == "recover" && marker == "journal" ? maintenanceAnchor :
                Path.Combine(maintenanceAnchor, "updates", currentGeneration, "suite");
            var maintenancePrevious = Path.Combine(maintenanceAnchor, "updates", previousGeneration, "suite");
            var maintenanceNext = Path.Combine(maintenanceAnchor, "updates", nextGeneration, "suite");
            foreach (var directory in new[] { maintenanceAnchor, maintenanceActive, maintenancePrevious, maintenanceNext }.Distinct())
            {
                var metadata = Installation(directory, directory == maintenanceAnchor ? null : maintenanceAnchor);
                metadata["repository"] = maintenanceRepository;
                if (marker == "active" && directory == maintenanceActive || marker == "previous" && directory == maintenancePrevious)
                    metadata["wholeSuiteProgram"] = directory == maintenanceActive ? currentGeneration : previousGeneration;
                Write(Path.Combine(directory, "state", "install.json"), metadata);
                Owner(directory);
                if (directory != maintenanceAnchor)
                    Write(Path.Combine(directory, "state", "local-upstream-owner.json"), new()
                    { ["schemaVersion"] = 1, ["anchorRoot"] = maintenanceAnchor, ["generation"] = Path.GetFileName(Path.GetDirectoryName(directory)) });
            }
            if (maintenanceActive != maintenanceAnchor)
                Write(Path.Combine(maintenanceAnchor, "state", "local-upstream-active.json"), new()
                {
                    ["schemaVersion"] = 1, ["anchorRoot"] = maintenanceAnchor, ["activeRoot"] = maintenanceActive,
                    ["previousRoot"] = maintenancePrevious, ["qpetHome"] = home, ["generation"] = currentGeneration,
                    ["activatedAt"] = at.ToString("O"), ["sourceCommit"] = sha
                });
            var journal = Path.Combine(maintenanceAnchor, "state", "local-upstream-transaction.json");
            Write(journal, new()
            {
                ["schemaVersion"] = 1, ["jobId"] = planId, ["phase"] = action == "recover" ? "quiescing" : "completed",
                ["qpetHome"] = home, ["oldRoot"] = action == "recover" ? maintenanceActive : maintenancePrevious,
                ["nextRoot"] = action == "recover" ? maintenanceNext : maintenanceActive,
                ["oldProgram"] = marker == "journal" ? "legacy" : null,
                ["nextProgram"] = marker == "journal" ? nextGeneration : null
            });
            var report = Report(new() { JobId = planId, Action = "update", StartedAt = at }, action == "recover" ? "failed" : "completed", "done");
            report["errorCode"] = action == "recover" ? "rollback_failed" : "";
            report["recoveryRequired"] = action == "recover";
            report["rollbackAvailable"] = action == "rollback";
            report["activated"] = true; report["healthVerified"] = true;
            Write(Path.Combine(maintenanceAnchor, "state", "local-upstream-update.json"), report);
            var sourceScript = Path.Combine(maintenanceRepository, "tools", "Update-QPetSuite.ps1");
            var retainedScript = Path.Combine(maintenanceAnchor, "control", "tools", "Update-QPetSuite.ps1");
            foreach (var script in new[] { sourceScript, retainedScript })
            {
                var tools = Path.GetDirectoryName(script)!;
                Directory.CreateDirectory(Path.Combine(tools, "upstream"));
                File.WriteAllText(script, "# Maintenance protocol fixture; never executed.");
                File.WriteAllText(Path.Combine(tools, "upstream", "local_update.py"), "PLAN_PROTOCOL = 1\n" +
                    (script == retainedScript && retainedWhole ? "WHOLE_SUITE_PROTOCOL = 1\n" : ""));
            }
            var maintenanceStarts = new List<ProcessStartInfo>();
            var maintenance = new LocalUpstreamUpdate(maintenanceAnchor, home, start =>
            {
                maintenanceStarts.Add(start);
                return Task.FromResult(new LocalUpstreamUpdate.WorkerIdentity(9201, at, start.FileName));
            }, _ => LocalUpstreamUpdate.WorkerState.Gone, () => at, true);
            return (maintenance, maintenanceStarts, maintenanceAnchor, journal, sourceScript, retainedScript);
        }
        foreach (var action in new[] { "recover", "rollback" })
        {
            foreach (var marker in new[] { "journal", "active", "previous", "component" })
            foreach (var supportedWhole in marker == "component" ? new[] { false } : new[] { true, false })
            {
                var fixture = MaintenanceFixture(action + "-" + marker + "-" + supportedWhole, action, marker, supportedWhole);
                var refused = false;
                try
                {
                    if (action == "recover") await fixture.Controller.RecoverAsync(CancellationToken.None);
                    else await fixture.Controller.RollbackAsync(CancellationToken.None);
                }
                catch (SuiteOperationException) { refused = true; }
                var needsWhole = marker != "component";
                check(needsWhole && !supportedWhole ? refused && fixture.Starts.Count == 0 :
                    !refused && fixture.Starts.Count == 1 && fixture.Starts[0].ArgumentList.Contains(needsWhole ? fixture.RetainedScript : fixture.SourceScript),
                    action + " uses the required controller capability for " + marker + " metadata; retained whole support=" + supportedWhole);
            }
        }
        foreach (var malformed in new[] { "home", "generation", "program" })
        {
            var fixture = MaintenanceFixture("invalid-" + malformed, "recover", "journal", true);
            var journal = JsonNode.Parse(File.ReadAllBytes(fixture.Journal))!.AsObject();
            if (malformed == "home") journal["qpetHome"] = Path.Combine(root, "different-private-home");
            else if (malformed == "generation") journal["nextRoot"] = Path.Combine(root, "unowned-generation");
            else journal["oldProgram"] = true;
            Write(fixture.Journal, journal);
            var refused = false;
            try { await fixture.Controller.RecoverAsync(CancellationToken.None); }
            catch (SuiteOperationException) { refused = true; }
            check(refused && fixture.Starts.Count == 0, "malformed " + malformed + " transaction evidence cannot select a recovery worker");
        }
    }
}
