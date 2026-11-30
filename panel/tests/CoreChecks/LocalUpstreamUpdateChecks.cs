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
        LocalUpstreamUpdate.UpdateRequest Approval(string? actual = null, string channel = "stable")
        {
            var id = new string('e', 32);
            var digest = new string('d', 64);
            Write(Path.Combine(actual ?? anchor, "state", "local-upstream-preview.json"), new()
            {
                ["schemaVersion"] = 1, ["preview"] = new JsonObject
                {
                    ["id"] = id, ["digest"] = digest, ["channel"] = channel,
                    ["fromCommit"] = sha, ["candidateCommit"] = new string('b', 40),
                    ["createdAt"] = at, ["expiresAt"] = at.AddHours(24), ["riskLevel"] = channel == "stable" ? "low" : "high",
                    ["reasons"] = new JsonArray(), ["files"] = new JsonArray(new JsonObject { ["path"] = "panel/Program.cs", ["change"] = "modified" }),
                    ["ci"] = channel == "stable" ? new JsonObject
                    {
                        ["runId"] = 23, ["runAttempt"] = 1,
                        ["url"] = "https://github.com/48ytw4q7zg-sudo/Q-PET/actions/runs/23",
                        ["mainHeadCommit"] = new string('b', 40), ["usingPreviousVerified"] = false
                    } : null
                }
            });
            return new(id, digest);
        }
        var uninstalled = new LocalUpstreamUpdate(anchor, home, supportedPlatform: true);
        check(!uninstalled.Get().Available && !Directory.Exists(anchor) && !Directory.Exists(home),
            "reading updater state for an uninstalled suite creates no private directories or files");
        check(new LocalUpstreamUpdate(anchor, home, supportedPlatform: false).Get() is { Available: false, Running: false, Status: "unavailable" },
            "unsupported platforms return a fixed unavailable updater capability");
        Write(Path.Combine(anchor, "state", "install.json"), Installation(anchor));
        Owner(anchor);
        Directory.CreateDirectory(Path.Combine(repository, "tools"));
        File.WriteAllText(Path.Combine(repository, "tools", "Update-QPetSuite.ps1"), "# Fixture entry; never executed.");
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
            try { await controller.StartAsync(cancelled.Token); } catch (OperationCanceledException) { refused = true; }
            check(refused && starts.IsEmpty && !File.Exists(Path.Combine(anchor, "state", "local-upstream-update-panel.json")),
                "cancellation before acceptance cannot create or launch an update job");
        }
        var missingPreview = false;
        try { await controller.StartAsync(CancellationToken.None); } catch (SuiteOperationException) { missingPreview = true; }
        check(missingPreview && starts.IsEmpty, "an apply without a reviewed preview cannot launch a worker");
        var advancedDenied = false;
        try { await controller.StartAsync(Approval(channel: "advanced"), CancellationToken.None); }
        catch (SuiteOperationException) { advancedDenied = true; }
        check(advancedDenied && starts.IsEmpty, "advanced source updates require a second explicit confirmation");
        var changedDenied = false;
        try { await controller.StartAsync(Approval() with { PreviewDigest = new string('f', 64) }, CancellationToken.None); }
        catch (SuiteOperationException) { changedDenied = true; }
        check(changedDenied && starts.IsEmpty, "a replaced preview digest is rejected before a worker is launched");
        var expiredDenied = false;
        try { await new LocalUpstreamUpdate(anchor, home, Launch, Inspect, () => at.AddDays(2), true).StartAsync(Approval(), CancellationToken.None); }
        catch (SuiteOperationException) { expiredDenied = true; }
        check(expiredDenied && starts.IsEmpty, "an expired preview cannot authorize a later update");
        var began = await controller.StartAsync(Approval(), CancellationToken.None);
        var launched = starts.Single();
        check(began is { Running: true, Action: "update", Status: "running" } && began.JobId.Length == 32 &&
            launched.UseShellExecute && !launched.RedirectStandardInput && !launched.RedirectStandardOutput && !launched.RedirectStandardError &&
            launched.WorkingDirectory == anchor && launched.ArgumentList.SequenceEqual(new[]
            {
                "-NoLogo", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File",
                Path.Combine(repository, "tools", "Update-QPetSuite.ps1"), "-Root", anchor, "-QPetHome", home, "-JobId", began.JobId,
                "-PreviewId", new string('e', 32), "-PreviewDigest", new string('d', 64)
            }),
            "the updater launches one detached fixed script with structured installed bindings and no panel-owned output pipes");
        var duplicate = await Controller().StartAsync(Approval(), CancellationToken.None);
        check(duplicate.JobId == began.JobId && starts.Count == 1 && Controller().Get().Running,
            "a fresh controller recovers the accepted process and duplicate starts never launch another worker");
        workers[nextPid] = LocalUpstreamUpdate.WorkerState.Gone;
        var handoff = Controller().Get();
        duplicate = await Controller().StartAsync(Approval(), CancellationToken.None);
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
        var again = await controller.StartAsync(Approval(), CancellationToken.None);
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
        var newest = await controller.StartAsync(Approval(), CancellationToken.None);
        workers[nextPid] = LocalUpstreamUpdate.WorkerState.Gone;
        workers[6001] = LocalUpstreamUpdate.WorkerState.Running;
        Write(reportFile, runningReport);
        var beforeReplay = starts.Count;
        var ownedEarlier = await Controller().StartAsync(Approval(), CancellationToken.None);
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
        foreach (var malformed in new[] { "[]", "{}", new string('x', 256 * 1024 + 1) })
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
        var accepted = ConcurrentController().StartAsync(Approval(concurrentAnchor), browser.Token);
        await entered.Task.WaitAsync(TimeSpan.FromSeconds(3));
        var pending = await ConcurrentController().StartAsync(Approval(concurrentAnchor), CancellationToken.None);
        browser.Cancel();
        release.SetResult(new(7001, at, "fixed-worker-fixture"));
        var acceptedResult = await accepted.WaitAsync(TimeSpan.FromSeconds(3));
        check(concurrentStarts == 1 && pending.JobId == acceptedResult.JobId && acceptedResult.Running,
            "cross-controller concurrent starts share the durable accepted job and a later browser cancellation cannot abort it");
        alive = false;
        var failedLauncher = new LocalUpstreamUpdate(concurrentAnchor, home,
            _ => throw new IOException("private-launch-failure"), _ => LocalUpstreamUpdate.WorkerState.Gone, () => at.AddSeconds(31), true);
        var failed = await failedLauncher.StartAsync(Approval(concurrentAnchor), CancellationToken.None);
        check(failed is { Status: "failed", Running: false, ErrorCode: "launch_failed" } &&
            !JsonSerializer.Serialize(failed, json).Contains("private-launch-failure"),
            "launcher failures are durable fixed diagnostics and never expose private exception text");

        var previewAnchor = Path.Combine(root, "preview-fixture");
        Write(Path.Combine(previewAnchor, "state", "install.json"), Installation(previewAnchor));
        Owner(previewAnchor);
        LocalUpstreamUpdate PreviewController() => new(previewAnchor, home, Launch, Inspect, () => at, true);
        var beforePreview = starts.Count;
        var checking = await PreviewController().PreviewAsync("stable", CancellationToken.None);
        check(checking is { Action: "preview", Channel: "stable", Running: true } && starts.Count == beforePreview + 1 &&
            starts.Last().ArgumentList.TakeLast(2).SequenceEqual(new[] { "-PreviewChannel", "stable" }),
            "preview launches the fixed worker in explicit stable-check mode without an apply request");
        Approval(previewAnchor);
        var previewPath = Path.Combine(previewAnchor, "state", "local-upstream-preview.json");
        var publicState = JsonNode.Parse(File.ReadAllText(previewPath))!.AsObject();
        var publicPreview = publicState["preview"]!.AsObject();
        publicPreview["id"] = checking.JobId;
        publicPreview["ci"]!["mainHeadCommit"] = new string('c', 40);
        publicPreview["ci"]!["usingPreviousVerified"] = true;
        publicPreview["rawApiKey"] = "private-unrecognized-preview-field";
        Write(previewPath, publicState);
        var previewReport = Report(checking, "preview_ready", "done");
        previewReport["channel"] = "stable";
        previewReport["checkVerified"] = true;
        previewReport["finishedAt"] = at.ToString("O");
        previewReport["preview"] = publicPreview.DeepClone();
        previewReport["backupRetention"] = 3; previewReport["backupsRetained"] = 4; previewReport["retentionProtected"] = true;
        var previewReportPath = Path.Combine(previewAnchor, "state", "local-upstream-update.json");
        Write(previewReportPath, previewReport);
        workers[nextPid] = LocalUpstreamUpdate.WorkerState.Gone;
        var readyPreview = PreviewController().Get();
        check(readyPreview is { Status: "preview_ready", Running: false, Preview.Ci.UsingPreviousVerified: true } &&
            readyPreview.Preview.Id == checking.JobId && readyPreview.Preview.Files.Single().Path == "panel/Program.cs" &&
            readyPreview.Message.Contains("上次已验证") && readyPreview is { BackupRetention: 3, BackupsRetained: 4, RetentionProtected: true } &&
            !JsonSerializer.Serialize(readyPreview, json).Contains("private-"),
            "immutable preview evidence survives restart, identifies the prior verified main SHA and reports protected extra backups without private fields");
        previewReport["preview"]!["files"]![0]!["path"] = "../private/home.json";
        Write(previewReportPath, previewReport);
        check(PreviewController().Get().ErrorCode == "state_invalid", "an escaping preview file list cannot be presented for approval");
        previewReport["preview"] = publicPreview.DeepClone();
        Write(previewReportPath, previewReport);
        var advancedRequest = Approval(previewAnchor, "advanced") with { ConfirmAdvanced = true };
        var advancedStart = await PreviewController().StartAsync(advancedRequest, CancellationToken.None);
        check(advancedStart is { Action: "update", Channel: "advanced", Running: true } &&
            starts.Last().ArgumentList.Last() == "-ConfirmAdvanced",
            "explicit advanced confirmation is passed with the immutable preview identity to the detached worker");
    }
}
