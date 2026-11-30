using System.Collections.Concurrent;
using System.Net;
using System.Text;
using System.Text.Json;
using System.Text.Json.Nodes;
using Microsoft.AspNetCore.Builder;
using Microsoft.AspNetCore.Hosting;
using Microsoft.AspNetCore.Hosting.Server;
using Microsoft.AspNetCore.Hosting.Server.Features;
using Microsoft.AspNetCore.Http;
using Microsoft.Extensions.DependencyInjection;
using Microsoft.Extensions.Logging;
using QPet;

internal static class UpstreamChecks
{
    internal static async Task RunAsync(string temporaryRoot, Action<bool, string> check)
    {
        var json = new JsonSerializerOptions(JsonSerializerDefaults.Web);
        var root = Path.Combine(temporaryRoot, "upstream-maintenance");
        var repository = Path.Combine(root, "repository");
        var stateDirectory = Path.Combine(root, "state");
        Directory.CreateDirectory(Path.Combine(repository, "deploy"));
        Directory.CreateDirectory(Path.Combine(repository, "third_party"));
        Directory.CreateDirectory(Path.Combine(root, "config"));
        Directory.CreateDirectory(stateDirectory);
        var repositories = new Dictionary<string, string>
        {
            ["llbot"] = "LuckyLilliaDev/LuckyLilliaBot",
            ["ntqq"] = "LuckyLilliaDev/lucky-lillia-plugin-ntqq-protocol",
            ["onebot11"] = "LuckyLilliaDev/lucky-lillia-plugin-onebot11",
            ["astrbot"] = "AstrBotDevs/AstrBot", ["maibot"] = "Mai-with-u/MaiBot",
            ["maiOneBot"] = "Mai-with-u/MaiBot-SnowLuma-Adapter",
        };
        const string project = "48ytw4q7zg-sudo/Q-PET";
        var installedSha = new string('c', 40); var mainSha = new string('a', 40); var oldSha = new string('b', 40);
        var reportSha = new string('f', 40);
        var advancedSha = new string('e', 40);
        var installFile = Path.Combine(stateDirectory, "install.json");
        File.WriteAllText(installFile, JsonSerializer.Serialize(new
        {
            repository, repositoryCommit = installedSha, repositoryDirty = true, installedAt = "2026-11-29T03:17:00Z",
            versions = repositories.Keys.ToDictionary(id => id, _ => "1.0.0"),
            sourceBuild = new { buildId = new string('d', 64), sources = repositories.Keys.ToDictionary(id => id, _ => new { upstreamCommit = installedSha }) },
            privateSecret = "private-install-fixture"
        }));
        File.WriteAllText(Path.Combine(root, "config", "suite.json"), "not-json: private-provider-api-key-fixture");
        var policyFile = Path.Combine(repository, "deploy", "upstream-policy.json");
        File.WriteAllText(policyFile, JsonSerializer.Serialize(new
        {
            schemaVersion = 1, enabled = true, autoMerge = true, repository = project, defaultBranch = "main", channel = "stable",
            workflow = "suite.yml", statusRef = "refs/notes/qpet-upstream-status", reportPath = "third_party/upstream-status.json",
            schedule = new { cron = "17 3 * * 1", timezone = "UTC" },
            components = repositories.ToDictionary(item => item.Key, item => new
                { repository = item.Value, strategy = item.Key == "onebot11" ? "npm-tags" : "github-releases" }),
            privateExtra = "private-policy-fixture"
        }));
        File.WriteAllText(Path.Combine(repository, "deploy", "components.lock.json"), JsonSerializer.Serialize(new
        {
            components = repositories.ToDictionary(item => item.Key, item => new
                { repository = "https://github.com/" + item.Value, version = "1.1.0", sourceCommit = oldSha })
        }));
        var reportStage = "blocked";
        JsonObject? weekly = null;
        object Report(string status) => new
        {
            schemaVersion = 1,
            lastAttempt = new { at = "2026-11-30T03:17:00Z", status, error = "private-report-error-fixture" },
            lastSuccess = new { checkedAt = "2026-11-29T03:17:00Z", baseCommit = oldSha,
                components = repositories.Keys.Select(id => new { id, currentVersion = "1.1.0", currentCommit = oldSha,
                    candidateVersion = "1.2.0", candidateCommit = mainSha, status = "available", privateSecret = "private-report-field" }).ToArray() },
            stage = new { status = reportStage }, weekly
        };
        File.WriteAllText(Path.Combine(repository, "third_party", "upstream-status.json"), JsonSerializer.Serialize(Report("ok")));
        var calls = new ConcurrentQueue<string>();
        var originalRequests = new ConcurrentQueue<(string Host, string Scheme, bool Credentials)>();
        var phase = "initial";
        var clock = DateTimeOffset.Parse("2026-11-30T04:00:00Z");
        var builder = WebApplication.CreateSlimBuilder(new WebApplicationOptions { Args = [] });
        builder.Logging.ClearProviders();
        builder.WebHost.ConfigureKestrel(options => options.Listen(IPAddress.Loopback, 0));
        await using var server = builder.Build();
        server.MapGet("/repos/{**path}", (HttpContext context) =>
        {
            var path = context.Request.Path.Value!;
            calls.Enqueue(path + context.Request.QueryString);
            if (phase == "denied") return Results.Json(new { error = "private-github-error-fixture" }, statusCode: 403);
            if (phase == "redirect") return Results.Redirect("https://untrusted.example.invalid/secret");
            if (path.EndsWith("/releases")) return Results.Json(new[]
            {
                new { tag_name = "v9.9.9-beta.4", prerelease = false, draft = false, target_commitish = "main" },
                new { tag_name = "1.4.0+build", prerelease = false, draft = false, target_commitish = "main" },
                new { tag_name = "v1.2.0", prerelease = false, draft = false, target_commitish = mainSha },
                new { tag_name = "v1.3.0", prerelease = true, draft = false, target_commitish = mainSha },
                new { tag_name = "v1.5.0", prerelease = false, draft = true, target_commitish = mainSha },
            });
            if (path.EndsWith("/tags")) return Results.Json(new[]
            {
                new { name = "v1.3.0", commit = new { sha = mainSha } },
                new { name = "v2.0.0-rc.1", commit = new { sha = oldSha } },
            });
            if (path.EndsWith("/commits/main")) return Results.Json(new { sha = phase == "main-advanced-workflow-failed" ? advancedSha : mainSha });
            if (path.EndsWith("/status"))
            {
                var statuses = new JsonArray();
                if (phase.StartsWith("commit-status", StringComparison.Ordinal))
                {
                    var url = phase switch
                    {
                        "commit-status-wrong-target" => "https://github.com/untrusted/other/actions/runs/104",
                        "commit-status-lookalike" => "https://github.com.evil.invalid/" + project + "/actions/runs/104",
                        "commit-status-credentials" => "https://private@github.com/" + project + "/actions/runs/104",
                        "commit-status-attempt" => "https://github.com/" + project + "/actions/runs/104/attempts/2",
                        "commit-status-bad-attempt" => "https://github.com/" + project + "/actions/runs/104/attempts/0",
                        _ => "https://github.com/" + project + "/actions/runs/104",
                    };
                    statuses.Add(new JsonObject
                    {
                        ["context"] = phase == "commit-status-other-context" ? "unrelated/green-check" : "qpet/upstream-integration",
                        ["state"] = phase == "commit-status-failed-first" ? "failure" : "success",
                        ["target_url"] = url, ["updated_at"] = "2026-11-30T04:02:00Z",
                    });
                    if (phase == "commit-status-failed-first") statuses.Add(new JsonObject
                    {
                        ["context"] = "qpet/upstream-integration", ["state"] = "success", ["target_url"] = url,
                        ["updated_at"] = "2026-11-29T04:02:00Z",
                    });
                }
                return Results.Json(new { sha = phase == "commit-status-old-sha" ? oldSha : mainSha, state = "success", statuses });
            }
            if (phase == "main-advanced-workflow-failed" && path.EndsWith("/actions/workflows/suite.yml/runs"))
                return Results.Json(new { error = "private-workflow-error-fixture" }, statusCode: 503);
            if (path.EndsWith("/actions/workflows/suite.yml/runs")) return Results.Json(new { workflow_runs = new[]
            {
                new { id = 102, head_branch = "main", head_sha = mainSha, status = phase == "initial" || phase.StartsWith("commit-status", StringComparison.Ordinal) ? "in_progress" : "completed",
                    conclusion = phase == "initial" || phase.StartsWith("commit-status", StringComparison.Ordinal) ? "" : "success", updated_at = "2026-11-30T04:01:00Z" },
                new { id = 101, head_branch = "main", head_sha = oldSha, status = "completed", conclusion = "success", updated_at = "2026-11-29T04:01:00Z" },
            } });
            if (path.EndsWith("/git/ref/notes/qpet-upstream-status"))
            {
                if (phase is "initial" or "legacy-report") return Results.NotFound();
                if (phase == "notes-ref-denied") return Results.Json(new { error = "private-notes-error-fixture" }, statusCode: 403);
                return Results.Json(new
                {
                    @ref = phase == "notes-wrong-ref" ? "refs/notes/untrusted-report" : "refs/notes/qpet-upstream-status",
                    @object = new { type = phase == "notes-wrong-type" ? "tag" : "commit",
                        sha = phase == "notes-wrong-sha" ? "https://untrusted.example.invalid/secret" :
                            phase == "notes-sha-newline" ? reportSha + "\n" : reportSha,
                        url = "https://untrusted.example.invalid/never-follow" },
                });
            }
            if (path.EndsWith("/contents/third_party/upstream-status.json"))
            {
                if (phase == "initial" && context.Request.Query["ref"] == "automation/upstream-status") return Results.NotFound();
                if (phase == "notes-content-missing" && context.Request.Query["ref"] == reportSha) return Results.NotFound();
                return Results.Json(new { encoding = "base64", content = Convert.ToBase64String(Encoding.UTF8.GetBytes(JsonSerializer.Serialize(Report("failed")))) });
            }
            if (path.EndsWith("/actions/workflows/upstream.yml")) return Results.Json(new { state = phase == "initial" ? "active" : "disabled_manually" });
            if (path.EndsWith("/actions/workflows/upstream.yml/runs")) return Results.Json(new { workflow_runs = new[]
            {
                new { id = 103, head_sha = oldSha, status = "completed", conclusion = "failure", updated_at = "2026-11-30T03:17:30Z" }
            } });
            if (path.EndsWith("/pulls")) return Results.Json(new[]
            {
                new { number = 7, html_url = "https://private.example.invalid/", head = new { @ref = "automation/upstream-deadbeef", sha = mainSha, repo = new { full_name = project } } },
                new { number = 8, html_url = "https://private.example.invalid/", head = new { @ref = "automation/upstream-foreign", sha = mainSha, repo = new { full_name = "untrusted/fork" } } },
                new { number = 9, html_url = "https://private.example.invalid/", head = new { @ref = "feature/unrelated", sha = mainSha, repo = new { full_name = project } } },
            });
            return Results.NotFound();
        });
        await server.StartAsync();
        try
        {
            var address = server.Services.GetRequiredService<IServer>().Features.Get<IServerAddressesFeature>()!.Addresses.Single();
            using var service = new UpstreamMaintenance(root, new ForwardHandler(new Uri(address), originalRequests), () => clock);
            var baseline = service.Get();
            check(baseline.Available && calls.IsEmpty && baseline.Components.Length == 6 && baseline.Report?.Source == "installed-seed",
                "maintenance reads the real installation and bundled policy without silently doing network requests");
            check(baseline.InstalledCommit == installedSha && baseline.InstalledDirty == true && baseline.Components.All(row =>
                row.InstalledVersion == "1.0.0" && row.BundledVersion == "1.1.0" && row.InstalledCommit == installedSha),
                "maintenance separates installed source provenance from the lock-file version");
            var first = await service.CheckAsync(CancellationToken.None);
            check(first.LastAttemptStatus == "ok" && !first.Stale && first.Components.Where(row => row.Id != "onebot11").All(row => row.LatestVersion == "1.2.0"),
                "real GitHub-shaped HTTP responses use strict stable tags even when a beta is incorrectly marked non-prerelease");
            check(first.Components.Single(row => row.Id == "onebot11").CandidateSource == "github-tag-reference" &&
                first.Components.Single(row => row.Id == "onebot11").LatestVersion == "1.3.0" &&
                first.Components.Single(row => row.Id == "onebot11").ReportCandidateVersion == "1.2.0",
                "npm-backed components label GitHub tags as references separately from recorded release candidates");
            check(first.MainCommit == mainSha && first.MainCheck?.Status == "in_progress" && first.LatestTestedCommit == oldSha,
                "an older successful CI run does not certify the current Q-PET main commit");
            check(first.Report?.Source == "main-seed" && first.Report.Commit == mainSha &&
                first.ReportUrl == "https://github.com/" + project + "/blob/" + mainSha + "/third_party/upstream-status.json" &&
                calls.Any(path => path.EndsWith("/git/ref/notes/qpet-upstream-status")) &&
                calls.Any(path => path.Contains("ref=" + mainSha)) &&
                first.UpdatePullRequests.Length == 1 && first.UpdatePullRequests[0].Url == "https://github.com/" + project + "/pull/7",
                "missing notes and legacy report fall back to an explicitly labelled exact-main baseline and trusted PR links");
            check(originalRequests.All(item => item.Host == "api.github.com" && item.Scheme == "https" && !item.Credentials) &&
                !JsonSerializer.Serialize(first, json).Contains("private-"),
                "maintenance only addresses fixed public GitHub sources and never reads or returns provider secrets or raw error bodies");
            var before = calls.Count;
            var cached = await service.CheckAsync(CancellationToken.None);
            check(cached.FromCache && calls.Count == before && cached.NextCheckAt == clock.AddMinutes(15),
                "check-now reuses fifteen-minute metadata to respect the public GitHub rate limit");
            var installed = JsonNode.Parse(File.ReadAllText(installFile))!.AsObject();
            installed["versions"]!["llbot"] = "1.2.0";
            File.WriteAllText(installFile, installed.ToJsonString());
            check(service.Get().Components.Single(row => row.Id == "llbot").Status == "current" && calls.Count == before,
                "cached upstream data is compared against current installation metadata after reinstall");

            clock = clock.AddMinutes(16); phase = "report-failed"; before = calls.Count;
            var second = await service.CheckAsync(CancellationToken.None);
            check(second.LastAttemptStatus == "ok" && second.Report is { AttemptStatus: "failed", Source: "automation-status-notes" } &&
                second.AutomationState == "disabled_manually" && second.AutomationRun?.Conclusion == "failure",
                "successful metadata retrieval still exposes failed weekly checks and disabled GitHub automation");
            check(second.Report?.Commit == reportSha && second.ReportUrl == "https://github.com/" + project + "/blob/" + reportSha + "/third_party/upstream-status.json" &&
                service.Get().ReportUrl == second.ReportUrl && calls.Skip(before).Any(path => path.EndsWith("?ref=" + reportSha)) &&
                !calls.Skip(before).Any(path => path.Contains("automation%2Fupstream-status") || path.EndsWith("?ref=" + mainSha)),
                "the fixed notes ref resolves to a commit-pinned report and immutable public link that survive cache reload");
            check(second.MainCheck is { Status: "completed", Conclusion: "success" } && second.LatestTestedCommit == mainSha,
                "only the exact successful current main run becomes the current tested version");

            weekly = WeeklyFixture("maibot-docs", "high");
            clock = clock.AddMinutes(16); phase = "weekly-report";
            var weeklyState = await service.CheckAsync(CancellationToken.None);
            var weeklyView = JsonSerializer.SerializeToNode(weeklyState, json)?["report"]?["weekly"];
            check(weeklyState.LastAttemptStatus == "ok" && weeklyView?["potentialImpact"]?.GetValue<bool>() == true &&
                weeklyView?["week"]?.GetValue<string>() == "2026-W49" && weeklyView?["risk"]?.GetValue<string>() == "high" &&
                weeklyView?["sources"]?.AsArray().Count == 8 &&
                weeklyView?["url"]?.GetValue<string>() == "https://github.com/" + project + "/blob/" + reportSha + "/docs/upstream-reports/2026-W49.md",
                "notes project the eight fixed source assessments and a computed immutable weekly Markdown link");
            check(JsonSerializer.SerializeToNode(service.Get(), json)?["report"]?["weekly"]?["week"]?.GetValue<string>() == "2026-W49",
                "strict weekly metadata survives cache reload without another GitHub request");
            var cacheFile = Path.Combine(stateDirectory, "upstream-check.json");
            var validCache = File.ReadAllText(cacheFile);
            foreach (var forgedField in new[] { "reportCommit", "modelAssisted", "schemaVersion" })
            {
                var forgedCache = JsonNode.Parse(validCache)!;
                forgedCache["report"]!["weekly"]![forgedField] = forgedField switch
                {
                    "modelAssisted" => JsonValue.Create(true), "schemaVersion" => JsonValue.Create(2),
                    _ => JsonValue.Create("https://untrusted.example.invalid/weekly"),
                };
                File.WriteAllText(cacheFile, forgedCache.ToJsonString());
                check(service.Get().Error.Contains("缓存") && !JsonSerializer.Serialize(service.Get(), json).Contains("untrusted.example.invalid"),
                    "persisted weekly metadata cannot inject a report identity, provenance or display link: " + forgedField);
            }
            foreach (var malformedHash in new[] { "baseCommit", "reportCommit", "headCommit" })
            {
                var forgedCache = JsonNode.Parse(validCache)!;
                var forgedWeekly = forgedCache["report"]!["weekly"]!;
                if (malformedHash == "headCommit") forgedWeekly["sources"]![0]![malformedHash] = new string('b', 40) + "\n";
                else forgedWeekly[malformedHash] = (malformedHash == "baseCommit" ? new string('a', 40) : reportSha) + "\n";
                if (malformedHash == "reportCommit") forgedCache["report"]!["commit"] = reportSha + "\n";
                var damagedBytes = forgedCache.ToJsonString(); File.WriteAllText(cacheFile, damagedBytes);
                check(service.Get().Error.Contains("缓存") && File.ReadAllText(cacheFile) == damagedBytes,
                    "persisted weekly hashes reject a trailing newline without rewriting the cache: " + malformedHash);
            }
            var weeklyIdentity = weeklyState.Report!.Weekly!;
            check((weeklyIdentity with { ReportCommit = reportSha + "\n" }).Url.Length == 0 &&
                (weeklyIdentity with { Week = weeklyIdentity.Week + "\n" }).Url.Length == 0 &&
                new UpstreamMaintenance.Snapshot { Report = weeklyState.Report with { Commit = reportSha + "\n" } }.ReportUrl ==
                    "https://github.com/" + project + "/blob/main/third_party/upstream-status.json",
                "report links cannot embed a newline-terminated SHA or ISO week in a GitHub path");
            File.WriteAllText(cacheFile, validCache);
            var currentClock = clock; var cachedRequests = calls.Count;
            clock = clock.AddDays(7);
            var expiredProjection = service.Get();
            check(expiredProjection.Report is { Weekly: null } && expiredProjection.Error.Length == 0 &&
                expiredProjection.Report.Commit == weeklyState.Report!.Commit && expiredProjection.MainCommit == weeklyState.MainCommit &&
                expiredProjection.LastAttemptAt == weeklyState.LastAttemptAt && expiredProjection.LastSuccessAt == weeklyState.LastSuccessAt &&
                calls.Count == cachedRequests && File.ReadAllText(cacheFile) == validCache,
                "crossing the Singapore week only clears the weekly projection while retaining metadata and untouched cache bytes");
            clock = currentClock;
            var boundary = WeeklyFixture(); boundary["generatedAt"] = "2026-11-29T16:00:00Z";
            check(UpstreamMaintenance.ParseWeekly(boundary, reportSha, clock)?.Week == "2026-W49",
                "weekly metadata uses the same Sunday 16:00 UTC to Singapore Monday ISO-week boundary as Actions");
            boundary["generatedAt"] = "2026-11-29T15:59:59Z";
            var boundaryRejected = false;
            try { UpstreamMaintenance.ParseWeekly(boundary, reportSha, clock); }
            catch (InvalidDataException) { boundaryRejected = true; }
            check(boundaryRejected, "a UTC Sunday timestamp cannot claim the next Singapore week before its actual boundary");
            var weekBoundary = DateTimeOffset.Parse("2026-11-29T16:00:00Z");
            foreach (var (generatedAt, checkedAt) in new[]
                { (weekBoundary.AddTicks(-1), weekBoundary), (weekBoundary, weekBoundary.AddTicks(-1)) })
            {
                var staleWeekRejected = false;
                try { UpstreamMaintenance.ParseWeekly(WeeklyFixture(at: generatedAt), reportSha, checkedAt); }
                catch (InvalidDataException) { staleWeekRejected = true; }
                check(staleWeekRejected, "weekly evidence must match the current Singapore week even within the five-minute clock allowance");
            }
            foreach (var invalidWeekly in new[] { "week", "old-week", "future", "repository", "duplicate", "aggregate", "model", "url", "base-sha-newline", "head-sha-newline" })
            {
                weekly = WeeklyFixture("maibot-docs", "high");
                switch (invalidWeekly)
                {
                    case "week": weekly["week"] = "2026-W99"; break;
                    case "old-week": weekly = WeeklyFixture("maibot-docs", "high", clock.AddDays(-7)); break;
                    case "future": weekly["generatedAt"] = "2026-12-07T03:17:00Z"; weekly["week"] = "2026-W50"; break;
                    case "repository": weekly["sources"]![7]!["repository"] = "attacker/docs"; break;
                    case "duplicate": weekly["sources"]![7]!["id"] = "llbot-docs"; break;
                    case "aggregate": weekly["potentialImpact"] = false; break;
                    case "model": weekly["modelAssisted"] = true; break;
                    case "url": weekly["url"] = "https://untrusted.example.invalid/weekly"; break;
                    case "base-sha-newline": weekly["baseCommit"] = new string('a', 40) + "\n"; break;
                    case "head-sha-newline": weekly["sources"]![0]!["headCommit"] = new string('b', 40) + "\n"; break;
                }
                clock = clock.AddMinutes(16);
                var rejectedWeekly = await service.CheckAsync(CancellationToken.None);
                check(rejectedWeekly.LastAttemptStatus == "failed" && rejectedWeekly.Stale &&
                    !JsonSerializer.Serialize(rejectedWeekly, json).Contains("untrusted.example.invalid"),
                    "weekly notes reject mismatched identity, provenance or aggregate metadata: " + invalidWeekly);
            }
            weekly = null;

            clock = clock.AddMinutes(16); phase = "legacy-report";
            var legacy = await service.CheckAsync(CancellationToken.None);
            check(legacy.LastAttemptStatus == "ok" && legacy.Report is { AttemptStatus: "failed", Source: "automation-status-branch", Commit: "" } &&
                legacy.ReportUrl == "https://github.com/" + project + "/blob/automation/upstream-status/third_party/upstream-status.json",
                "an absent notes ref still reads and labels an existing legacy report without claiming it is a bundled seed");
            var notesPolicy = File.ReadAllText(policyFile);
            var legacyPolicy = JsonNode.Parse(notesPolicy)!.AsObject();
            legacyPolicy.Remove("statusRef"); legacyPolicy["statusBranch"] = "automation/upstream-status";
            File.WriteAllText(policyFile, legacyPolicy.ToJsonString());
            clock = clock.AddMinutes(16); phase = "report-failed";
            var legacyConfiguration = await service.CheckAsync(CancellationToken.None);
            check(legacyConfiguration.Available && legacyConfiguration.LastAttemptStatus == "ok" && legacyConfiguration.Report?.Source == "automation-status-notes",
                "an older fixed-branch policy remains compatible while the updated reader prefers durable notes reports");
            File.WriteAllText(policyFile, notesPolicy);
            foreach (var notesFailure in new[] { "notes-wrong-ref", "notes-wrong-type", "notes-wrong-sha", "notes-sha-newline", "notes-ref-denied", "notes-content-missing" })
            {
                var lastSuccess = service.Get().LastSuccessAt;
                clock = clock.AddMinutes(16); phase = notesFailure; before = calls.Count;
                var brokenNotes = await service.CheckAsync(CancellationToken.None);
                check(brokenNotes.LastAttemptStatus == "failed" && brokenNotes.Stale && brokenNotes.LastSuccessAt == lastSuccess &&
                    !calls.Skip(before).Any(path => path.Contains("automation%2Fupstream-status") || path.EndsWith("?ref=" + mainSha)) &&
                    !JsonSerializer.Serialize(brokenNotes, json).Contains("private-notes-error"),
                    "notes failure cannot silently fall back to old reports or follow untrusted reference values: " + notesFailure);
                if (notesFailure == "notes-sha-newline") check(!calls.Skip(before).Any(path => path.Contains("/contents/third_party/upstream-status.json")),
                    "maintenance rejects a newline-terminated notes commit before constructing any pinned content request");
            }

            clock = clock.AddMinutes(16); phase = "commit-status-valid";
            var attested = await service.CheckAsync(CancellationToken.None);
            check(attested.LastAttemptStatus == "ok" && attested.MainValidationSource == "upstream-integration" &&
                attested.MainCheck is { Status: "completed", Conclusion: "success" } && attested.MainCheck.Commit == mainSha &&
                attested.MainCheck.Url == "https://github.com/" + project + "/actions/runs/104" && attested.LatestTestedCommit == mainSha,
                "an exact-main upstream-integration attestation can prove reusable validation with a same-repository Actions URL");
            clock = clock.AddMinutes(16); phase = "commit-status-attempt";
            var attemptedProof = await service.CheckAsync(CancellationToken.None);
            check(attemptedProof.MainValidationSource == "upstream-integration" &&
                attemptedProof.MainCheck?.Url == "https://github.com/" + project + "/actions/runs/104/attempts/2",
                "trusted attestation links preserve a positive exact run attempt without accepting arbitrary path suffixes");
            clock = clock.AddMinutes(16); phase = "main-advanced-workflow-failed";
            var advanced = await service.CheckAsync(CancellationToken.None);
            check(advanced.LastAttemptStatus == "failed" && advanced.Stale && advanced.MainCommit == advancedSha &&
                advanced.MainCheck is null && advanced.MainValidationSource.Length == 0 &&
                advanced.LatestTestedCommit == mainSha && advanced.LatestTestedUrl == attemptedProof.LatestTestedUrl &&
                advanced.LastSuccessAt == attemptedProof.LastSuccessAt,
                "main advancing before a failed workflow request clears old proof while preserving historical validation");
            before = calls.Count;
            var advancedCached = await service.CheckAsync(CancellationToken.None);
            check(advancedCached.FromCache && calls.Count == before && advancedCached.MainCommit == advancedSha &&
                advancedCached.LastAttemptStatus == "failed" && advancedCached.Stale && advancedCached.MainCheck is null &&
                advancedCached.MainValidationSource.Length == 0 && advancedCached.LatestTestedCommit == mainSha,
                "persisted failure cache cannot restore the previous main's successful proof or bypass the check interval");
            foreach (var rejectedPhase in new[] { "commit-status-old-sha", "commit-status-wrong-target", "commit-status-lookalike",
                "commit-status-credentials", "commit-status-other-context", "commit-status-failed-first", "commit-status-bad-attempt" })
            {
                clock = clock.AddMinutes(16); phase = rejectedPhase;
                var rejected = await service.CheckAsync(CancellationToken.None);
                check(rejected.MainValidationSource != "upstream-integration" && rejected.MainCheck?.Conclusion != "success" &&
                    rejected.LatestTestedCommit == oldSha && (rejectedPhase != "commit-status-old-sha" || rejected.LastAttemptStatus == "failed"),
                    "upstream validation refuses misleading combined status: " + rejectedPhase);
            }
            var beforeDenialSuccess = service.Get().LastSuccessAt;
            clock = clock.AddMinutes(16); phase = "denied";
            var failure = await service.CheckAsync(CancellationToken.None);
            check(failure.LastAttemptStatus == "failed" && failure.Stale && failure.LastSuccessAt == beforeDenialSuccess &&
                failure.Components.All(row => row.Status == "failed") && failure.Error.Contains("限流") &&
                !JsonSerializer.Serialize(failure, json).Contains("private-github-error"),
                "rate-limit failures preserve the previous successful timestamp while marking every unrefreshed component stale");
            check(service.Get().LastAttemptStatus == "failed", "failure status survives panel refresh and cannot revert to an old green success");
            clock = clock.AddMinutes(16); phase = "redirect";
            var redirected = await service.CheckAsync(CancellationToken.None);
            check(redirected.LastAttemptStatus == "failed" && redirected.Error.Contains("跳转"),
                "GitHub redirects are refused instead of following an untrusted metadata endpoint");
            var originalPolicy = File.ReadAllText(policyFile);
            File.WriteAllText(policyFile, originalPolicy.Replace(project, "attacker/other"));
            before = calls.Count;
            var invalid = await service.CheckAsync(CancellationToken.None);
            check(!invalid.Available && calls.Count == before,
                "a modified maintenance policy cannot redirect public checks to arbitrary repositories");
            File.WriteAllText(policyFile, originalPolicy);
            foreach (var invalidRef in new[] { "refs/heads/main", "refs/notes/untrusted", "https://untrusted.example.invalid/report" })
            {
                var modified = JsonNode.Parse(originalPolicy)!.AsObject();
                modified["statusRef"] = invalidRef;
                File.WriteAllText(policyFile, modified.ToJsonString());
                before = calls.Count;
                var rejected = await service.CheckAsync(CancellationToken.None);
                check(!rejected.Available && calls.Count == before,
                    "modified policy cannot choose an arbitrary report ref or URL: " + invalidRef);
            }
            File.WriteAllText(policyFile, originalPolicy);
            installed.Remove("repositoryCommit"); installed.Remove("repositoryDirty");
            File.WriteAllText(installFile, installed.ToJsonString());
            check(service.Get().InstalledCommit.Length == 0 && service.Get().InstalledDirty is null,
                "older or ZIP installations retain unknown commit provenance rather than borrowing current main");
            File.Delete(Path.Combine(stateDirectory, "upstream-check.json"));
            foreach (var stage in new[] { "testing", "merged", "awaiting_review", "validation_failed", "merge_blocked", "identity_changed", "main_updated_pending_pr" })
            {
                reportStage = stage;
                File.WriteAllText(Path.Combine(repository, "third_party", "upstream-status.json"), JsonSerializer.Serialize(Report("ok")));
                check(service.Get().Report?.Stage == stage, "maintenance preserves the real publish/validation phase: " + stage);
            }
        }
        finally { await server.StopAsync(); }
    }

    internal static JsonObject WeeklyFixture(string affected = "", string risk = "low", DateTimeOffset? at = null)
    {
        var generated = at ?? DateTimeOffset.Parse("2026-11-30T03:17:00Z");
        var local = generated.ToOffset(TimeSpan.FromHours(8)).DateTime;
        var week = $"{System.Globalization.ISOWeek.GetYear(local):D4}-W{System.Globalization.ISOWeek.GetWeekOfYear(local):D2}";
        var sources = new[]
        {
            ("llbot", "LLBot", "LuckyLilliaDev/LuckyLilliaBot", "component"),
            ("ntqq", "LLBot NTQQ", "LuckyLilliaDev/lucky-lillia-plugin-ntqq-protocol", "component"),
            ("onebot11", "LLBot OneBot11", "LuckyLilliaDev/lucky-lillia-plugin-onebot11", "component"),
            ("astrbot", "AstrBot", "AstrBotDevs/AstrBot", "component"),
            ("maibot", "MaiBot", "Mai-with-u/MaiBot", "component"),
            ("maiOneBot", "MaiBot OneBot adapter", "Mai-with-u/MaiBot-SnowLuma-Adapter", "component"),
            ("llbot-docs", "LLBot 独立文档", "LuckyLilliaDev/LuckyLilliaDoc", "documentation"),
            ("maibot-docs", "MaiBot 独立文档", "Mai-with-u/docs", "documentation"),
        };
        return JsonSerializer.SerializeToNode(new
        {
            schemaVersion = 1, week, generatedAt = generated.ToString("O"), baseCommit = new string('a', 40),
            modelAssisted = false, potentialImpact = affected.Length > 0, risk = affected.Length > 0 ? risk : "low", complete = true,
            sources = sources.Select(item => new
            {
                id = item.Item1, name = item.Item2, repository = item.Item3, kind = item.Item4,
                headCommit = new string('b', 40), potentialImpact = item.Item1 == affected,
                risk = item.Item1 == affected ? risk : "low", uncertainty = Array.Empty<string>(),
                // Only the bounded identity and assessment projection is used.
                // External prose/links never become a desktop navigation target.
                summary = "private-untrusted-weekly-prose-fixture",
                links = new[] { new { url = "https://untrusted.example.invalid/never-follow" } },
            }).ToArray()
        })!.AsObject();
    }

    private sealed class ForwardHandler(Uri target, ConcurrentQueue<(string Host, string Scheme, bool Credentials)> requests) : HttpMessageHandler
    {
        private readonly HttpMessageInvoker transport = new(new SocketsHttpHandler { AllowAutoRedirect = false, UseCookies = false });
        protected override async Task<HttpResponseMessage> SendAsync(HttpRequestMessage request, CancellationToken cancellationToken)
        {
            requests.Enqueue((request.RequestUri!.Host, request.RequestUri.Scheme,
                request.Headers.Authorization is not null || request.Headers.Contains("Cookie")));
            using var forwarded = new HttpRequestMessage(request.Method, new Uri(target, request.RequestUri.PathAndQuery));
            foreach (var header in request.Headers) forwarded.Headers.TryAddWithoutValidation(header.Key, header.Value);
            return await transport.SendAsync(forwarded, cancellationToken);
        }
        protected override void Dispose(bool disposing) { if (disposing) transport.Dispose(); base.Dispose(disposing); }
    }
}
