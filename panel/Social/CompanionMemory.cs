namespace QPet.Social;

using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using System.Text.Json.Serialization;
using System.Text.RegularExpressions;
using QPet.Core;

/// <summary> durable memory card note.</summary>
internal sealed record MemoryNote(string Id, string Text, string Kind, string SourceId, DateTimeOffset UpdatedAt, double Score);

/// <summary> a recently attended conversation line.</summary>
internal sealed record RecentLine(string Id, string Speaker, string Text, bool IsSelf, DateTimeOffset At);

/// <summary> a pending ask/share intention tied to its source notes.</summary>
internal sealed record MemoryIntent(string Id, string Kind, string Text, string SourceId, DateTimeOffset CreatedAt);

/// <summary> point-in-time view of a scope's live memory.</summary>
internal sealed record MemorySnapshot(
    IReadOnlyList<MemoryNote> Card,
    IReadOnlyList<RecentLine> Recent,
    string? ResumeCue,
    IReadOnlyList<MemoryIntent> Intents,
    DateTimeOffset? LastInteraction);

/// <summary>
/// Offline, per-scope companion memory card. All state lives under
/// <c>{root}/memory/active</c> (rebuildable live cards) and <c>{root}/memory/archive</c>
/// (immutable, one JSON object per authorized event, used only for retry dedupe).
/// </summary>
internal sealed class CompanionMemory
{
    private const string ActiveDir = "active";
    private const string ArchiveDir = "archive";
    private const string Scheme = "qpet-memory-v1";
    private const string SensitiveMarker = "[敏感内容已省略]";
    private const double Threshold = 0.15;
    private const double RegularHalfLifeDays = 3.0;
    private const double StatedHalfLifeDays = 10.0;
    private const double Reinforcement = 0.5;
    private const double NoteBase = 1.0;
    private const int MaxNotes = 24;
    private const int MaxRecent = 8;
    private const int MaxIntents = 12;
    private const int MaxNoteLength = 120;
    private const int MaxLineLength = 400;
    private const int MaxIntentLength = 160;
    private const int MaxCueLength = 200;
    private static readonly TimeSpan RecentTtl = TimeSpan.FromMinutes(30);
    private static readonly TimeSpan CueTtl = TimeSpan.FromDays(3);

    private static readonly string[] NoteIndicators =
    {
        "记住", "我叫", "我喜欢", "我准备", "我打算", "我在", "想弄明白", "我想", "计划", "下次",
    };

    private static readonly string[] AskCues = { "想弄明白", "我想知道", "我想了解", "想搞懂", "想问问", "想明白" };
    private static readonly string[] ShareCues = { "我准备", "我打算", "计划", "下次", "我想做", "我要去", "我要做" };

    private static readonly Regex[] SensitivePatterns =
    {
        // ASCII token boundaries also recognize keys pasted directly beside Chinese text.
        new(@"(?i)(?<![A-Za-z0-9_])bearer\s+[A-Za-z0-9\-._~+/=]{8,}", RegexOptions.Compiled, TimeSpan.FromSeconds(1)),
        new(@"(?<![A-Za-z0-9_])sk-[A-Za-z0-9_-]{16,}", RegexOptions.Compiled, TimeSpan.FromSeconds(1)),
        new(@"(?<![A-Za-z0-9_])(?:gh[pousr]_|github_pat_)[A-Za-z0-9_]{20,}", RegexOptions.Compiled, TimeSpan.FromSeconds(1)),
        new(@"(?<![A-Za-z0-9_])AKIA[0-9A-Z]{16}(?![A-Za-z0-9_])", RegexOptions.Compiled, TimeSpan.FromSeconds(1)),
        new(@"(?<![A-Za-z0-9_])eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}", RegexOptions.Compiled, TimeSpan.FromSeconds(1)),
        new(@"-----BEGIN [A-Z ]*PRIVATE KEY-----", RegexOptions.Compiled, TimeSpan.FromSeconds(1)),
        new(@"(?i)(api[_\- ]?key|access[_\- ]?key|secret[_\- ]?key|client[_\- ]?secret|app[_\- ]?secret|token|password|passwd|pwd)\s*[:=：]\s*\S{4,}", RegexOptions.Compiled, TimeSpan.FromSeconds(1)),
        new(@"(密码|口令|暗号|私钥|密钥|授权码|验证码|校验码|动态码|提取码)\s*[:：=是为]?\s*[A-Za-z0-9@#$%^&*!_.\-]{4,}", RegexOptions.Compiled, TimeSpan.FromSeconds(1)),
        new(@"(?i)(验证码|校验码|动态码|confirmation code|verification code|security code|one[- ]time code|otp)\D{0,8}(\d[ -]?){4,8}", RegexOptions.Compiled, TimeSpan.FromSeconds(1)),
        new(@"(?i)(密码|password|passwd|pwd)\s*(是|为|=|:|：)?\s*\S{1,32}\s*(吗|么)?[?？]", RegexOptions.Compiled, TimeSpan.FromSeconds(1)),
    };

    private static readonly JsonSerializerOptions Json = new()
    {
        WriteIndented = false,
        DefaultIgnoreCondition = System.Text.Json.Serialization.JsonIgnoreCondition.Never,
    };

    private static readonly JsonSerializerOptions JsonRead = new()
    {
        PropertyNameCaseInsensitive = true,
    };

    private readonly string root;
    private readonly object gate = new();

    public CompanionMemory(string root)
    {
        if (string.IsNullOrWhiteSpace(root))
        {
            throw new ArgumentException("root must be a non-empty local folder path.", nameof(root));
        }

        this.root = Path.GetFullPath(root);
    }

    /// <summary>
    /// Records one authorized conversation event. Archives it immutably (dedupe by scope+event),
    /// and, when attended, updates live context, notes, intents and interaction time.
    /// </summary>
    public bool Record(string scope, string eventId, string speaker, string text, bool self, DateTimeOffset now, bool attend)
    {
        var scopeKey = RequireKey(scope, nameof(scope));
        var eventKey = RequireKey(eventId, nameof(eventId));
        lock (this.gate)
        {
            if (HasEvent(scopeKey, eventKey)) return false;
            // Reject an unknown active-card schema before archiving an event.
            // Otherwise a retry could be deduplicated without ever updating
            // its live card after the compatible application is restored.
            var state = Load(scopeKey, now);
            var archived = Archive(scopeKey, eventKey, speaker, text, self, now, attend);
            if (!archived)
            {
                return false;
            }

            if (!attend)
            {
                return true;
            }

            var textClean = Sanitize(text);
            state.Revision++;
            var hasLine = textClean.Length > 0 && textClean != SensitiveMarker;
            if (hasLine)
            {
                var line = new LineState
                {
                    Id = Clamp(eventKey,128),
                    Speaker = Clamp(Sanitize(speaker), 64),
                    Text = Clamp(textClean, MaxLineLength),
                    IsSelf = self,
                    At = Utc(now),
                };
                state.Recent.Add(line);
                while (state.Recent.Count > MaxRecent)
                {
                    state.Recent.RemoveAt(0);
                }
            }

            if (!self)
            {
                state.LastInteraction = Utc(now);
                if (hasLine)
                {
                    DeriveNotes(state, textClean, eventKey, now);
                    DeriveIntents(state, textClean, eventKey, now);
                }
            }

            Decay(state, now);
            Save(scopeKey, state);
            return true;
        }
    }

    /// <summary>Explicitly upserts or reinforces a note with new explicit evidence.</summary>
    public void Remember(string scope, string text, string sourceId, string kind, DateTimeOffset now)
    {
        var scopeKey = RequireKey(scope, nameof(scope));
        var clean = Sanitize(text);
        if (string.IsNullOrWhiteSpace(clean) || clean == SensitiveMarker)
        {
            return;
        }

        lock (this.gate)
        {
            var state = Load(scopeKey, now);
            var noteText = NormalizeNote(clean);
            if (noteText.Length == 0)
            {
                return;
            }

            var id = ShortHash("note|" + noteText);
            state.Forgotten.Remove(id);
            state.Revision++;
            var existing = state.Notes.FirstOrDefault(n => n.Id == id);
            if (existing is null)
            {
                state.Notes.Add(new NoteState
                {
                    Id = id,
                    Text = noteText,
                    Kind = NormalizeKind(kind),
                    SourceId = Clamp(sourceId, 128),
                    UpdatedAt = Utc(now),
                    TouchedAt = Utc(now),
                    Base = NoteBase,
                });
            }
            else if (!string.Equals(existing.SourceId, sourceId, StringComparison.Ordinal))
            {
                // Reinforce only when backed by new explicit evidence.
                existing.UpdatedAt = Utc(now);
                existing.TouchedAt = Utc(now);
                existing.Base = Math.Min(2.0, Math.Max(existing.Base, ScoreOf(existing, now)) + Reinforcement);
                existing.SourceId = Clamp(sourceId, 128);
                existing.Kind = NormalizeKind(kind);
            }
            else
            {
                existing.UpdatedAt = Utc(now);
            }

            while (state.Notes.Count > MaxNotes)
            {
                DropNote(state, state.Notes.MinBy(n => ScoreOf(n, now))!.Id);
            }

            Decay(state, now);
            Save(scopeKey, state);
        }
    }

    /// <summary>Reads the live card and prunes expired entries without reinforcing them.</summary>
    public MemorySnapshot Snapshot(string scope, DateTimeOffset now)
    {
        var scopeKey = RequireKey(scope, nameof(scope));
        lock (this.gate)
        {
            var state = Load(scopeKey, now);
            int previousCount=state.Notes.Count+state.Intents.Count;
            Decay(state, now);
            state.Intents.RemoveAll(i=>now-i.CreatedAt>TimeSpan.FromDays(10));
            if(previousCount!=state.Notes.Count+state.Intents.Count){state.Revision++;Save(scopeKey,state);}
            return Build(state, now);
        }
    }

    /// <summary>Explicitly forgets a note, tombstones it and drops linked intents.</summary>
    public bool Forget(string scope, string noteId, DateTimeOffset now)
    {
        var scopeKey = RequireKey(scope, nameof(scope));
        if (string.IsNullOrWhiteSpace(noteId))
        {
            return false;
        }

        lock (this.gate)
        {
            var state = Load(scopeKey, now);
            var note = state.Notes.FirstOrDefault(n => n.Id == noteId);
            if (note is null)
            {
                return false;
            }

            state.Revision++;
            DropNote(state, note.Id);
            state.Forgotten.Add(note.Id);
            PurgeMentions(state, note.Text);
            Decay(state, now);
            Save(scopeKey, state);
            return true;
        }
    }

    /// <summary>Sets (or clears) the scoped resume cue.</summary>
    public void SetCue(string scope, string? cue, DateTimeOffset now)
    {
        var scopeKey = RequireKey(scope, nameof(scope));
        lock (this.gate)
        {
            var state = Load(scopeKey, now);
            state.Revision++;
            if (string.IsNullOrWhiteSpace(cue))
            {
                state.Cue = null;
                state.CueAt = null;
            }
            else
            {
                var clean = Sanitize(cue);
                if (clean.Length == 0)
                {
                    state.Cue = null;
                    state.CueAt = null;
                }
                else
                {
                    state.Cue = Clamp(clean, MaxCueLength);
                    state.CueAt = Utc(now);
                }
            }

            Save(scopeKey, state);
        }
    }

    /// <summary>Marks an intent consumed; it disappears from later snapshots.</summary>
    public bool MarkIntentUsed(string scope, string intentId, DateTimeOffset now)
    {
        var scopeKey = RequireKey(scope, nameof(scope));
        if (string.IsNullOrWhiteSpace(intentId))
        {
            return false;
        }

        lock (this.gate)
        {
            var state = Load(scopeKey, now);
            var intent = state.Intents.FirstOrDefault(i => i.Id == intentId);
            if (intent is null)
            {
                return false;
            }

            state.Revision++;
            state.Intents.Remove(intent);
            Save(scopeKey, state);
            return true;
        }
    }

    /// <summary>
    /// Returns the fixed sensitive marker when the text likely carries credentials,
    /// verification codes or private keys; otherwise the trimmed original text.
    /// Apply to user text and model output alike before persistence or injection.
    /// </summary>
    public static string Sanitize(string text)
    {
        if (string.IsNullOrEmpty(text))
        {
            return string.Empty;
        }

        var trimmed = text.Trim();
        foreach (var pattern in SensitivePatterns)
        {
            if (pattern.IsMatch(trimmed))
            {
                return SensitiveMarker;
            }
        }

        return trimmed;
    }

    private static void DeriveNotes(MemoryState state, string text, string sourceId, DateTimeOffset now)
    {
        var idx = IndexOfAny(text, NoteIndicators);
        if (idx < 0)
        {
            return;
        }

        var candidate = NormalizeNote(text.Substring(idx));
        if (candidate.Length < 4 || candidate.Length > MaxNoteLength)
        {
            return;
        }

        var id = ShortHash("note|" + candidate);
        if (state.Forgotten.Contains(id))
        {
            return;
        }

        var existing = state.Notes.FirstOrDefault(n => n.Id == id);
        if (existing is not null)
        {
            // A repeated grounded statement in a new event is new explicit evidence.
            if (!string.Equals(existing.SourceId, sourceId, StringComparison.Ordinal))
            {
                existing.UpdatedAt = Utc(now);
                existing.TouchedAt = Utc(now);
                existing.Base = Math.Min(2.0, Math.Max(existing.Base, ScoreOf(existing, now)) + Reinforcement);
                existing.SourceId = sourceId;
            }

            return;
        }

        state.Notes.Add(new NoteState
        {
            Id = id,
            Text = candidate,
            Kind = KindFor(candidate),
            SourceId = sourceId,
            UpdatedAt = Utc(now),
            TouchedAt = Utc(now),
            Base = NoteBase,
        });
    }

    private static void DeriveIntents(MemoryState state, string text, string sourceId, DateTimeOffset now)
    {
        var intentText = ExtractIntent(text, out var kind);
        if (intentText.Length == 0)
        {
            return;
        }

        var id = ShortHash("intent|" + intentText);
        if (state.Intents.Any(i => i.Id == id))
        {
            return;
        }

        var linked = state.Notes
            .Where(n => intentText.Contains(n.Text, StringComparison.Ordinal) || n.Text.Contains(intentText, StringComparison.Ordinal))
            .Select(n => n.Id)
            .ToArray();
        state.Intents.Add(new IntentState
        {
            Id = id,
            Kind = kind,
            Text = intentText,
            SourceId = sourceId,
            CreatedAt = Utc(now),
            NoteIds = linked,
        });
        while (state.Intents.Count > MaxIntents)
        {
            state.Intents.RemoveAt(0);
        }
    }

    private static string ExtractIntent(string text, out string kind)
    {
        kind = "share";
        var askIdx = IndexOfAny(text, AskCues);
        var shareIdx = IndexOfAny(text, ShareCues);
        int idx;
        if (askIdx < 0 && shareIdx < 0)
        {
            return string.Empty;
        }

        if (askIdx >= 0 && (shareIdx < 0 || askIdx <= shareIdx))
        {
            idx = askIdx;
            kind = "ask";
        }
        else
        {
            idx = shareIdx;
        }

        var candidate = NormalizeNote(text.Substring(idx));
        if (candidate.Length < 6 || candidate.Length > MaxIntentLength)
        {
            return string.Empty;
        }

        return candidate;
    }

    private static void Decay(MemoryState state, DateTimeOffset now)
    {
        foreach (var note in state.Notes.Where(n => ScoreOf(n, now) < Threshold).ToArray())
        {
            DropNote(state, note.Id);
        }
    }

    private static void DropNote(MemoryState state, string noteId)
    {
        var note = state.Notes.FirstOrDefault(n => n.Id == noteId);
        if (note is null)
        {
            return;
        }

        state.Notes.Remove(note);
        foreach (var intent in state.Intents.Where(i => i.NoteIds.Contains(note.Id)).ToArray())
        {
            state.Intents.Remove(intent);
        }

        PurgeMentions(state, note.Text);
    }

    private static void PurgeMentions(MemoryState state, string noteText)
    {
        if (noteText.Length < 4)
        {
            return;
        }

        state.Recent.RemoveAll(l => l.Text.Contains(noteText, StringComparison.Ordinal));
        if (state.Cue is not null && state.Cue.Contains(noteText, StringComparison.Ordinal))
        {
            state.Cue = null;
            state.CueAt = null;
        }
    }

    private static double ScoreOf(NoteState note, DateTimeOffset now)
    {
        var halfLife = note.Kind is "preference" or "fact" ? StatedHalfLifeDays : RegularHalfLifeDays;
        var ageDays = Math.Max(0.0, (now - note.TouchedAt).TotalDays);
        return note.Base * Math.Pow(0.5, ageDays / halfLife);
    }

    private MemorySnapshot Build(MemoryState state, DateTimeOffset now)
    {
        var notes = state.Notes
            .Select(n => new { s = n, score = ScoreOf(n, now) })
            .OrderByDescending(x => x.score)
            .Take(MaxNotes)
            .Select(x => new MemoryNote(x.s.Id, x.s.Text, x.s.Kind, x.s.SourceId, x.s.UpdatedAt, Math.Round(x.score, 4)))
            .ToArray();

        var recent = state.Recent
            .Where(l => now - l.At <= RecentTtl)
            .OrderBy(l => l.At)
            .Select(l => new RecentLine(l.Id, l.Speaker, l.Text, l.IsSelf, l.At))
            .ToArray();

        string? cue = null;
        if (state.Cue is not null && state.CueAt is not null && now - state.CueAt.Value <= CueTtl)
        {
            cue = state.Cue;
        }

        var liveIds = state.Notes.Select(n => n.Id).ToHashSet(StringComparer.Ordinal);
        var intents = state.Intents
            .Where(i => i.NoteIds.Length == 0 || i.NoteIds.Any(liveIds.Contains))
            .OrderBy(i => i.CreatedAt)
            .Select(i => new MemoryIntent(i.Id, i.Kind, i.Text, i.SourceId, i.CreatedAt))
            .ToArray();

        return new MemorySnapshot(notes, recent, cue, intents, state.LastInteraction);
    }

    private (string Current,string Legacy) ArchivePaths(string scope,string eventId)
    {
        var dir=Path.Combine(root,"memory",ArchiveDir);
        var identity=ShortHash("archive|"+scope+"|"+eventId);
        return(Path.Combine(dir,identity[..2],identity+".json"),Path.Combine(dir,identity+".json"));
    }

    internal bool HasEvent(string scope,string eventId)
    {
        var (current,legacy)=ArchivePaths(scope,eventId);
        return File.Exists(current)||File.Exists(legacy);
    }

    private bool Archive(string scopeKey, string eventKey, string speaker, string text, bool self, DateTimeOffset now, bool attend)
    {
        var (path,legacy)=ArchivePaths(scopeKey,eventKey);
        if (File.Exists(path) || File.Exists(legacy))
        {
            return false;
        }
        Directory.CreateDirectory(Path.GetDirectoryName(path)!);

        var textClean = Sanitize(text);
        var payload = JsonSerializer.SerializeToUtf8Bytes(new ArchivedEvent
        {
            Scheme = Scheme,
            ScopeHash = ShortHash(scopeKey),
            EventHash = ShortHash(eventKey),
            SourceId = eventKey,
            Speaker = Clamp(Sanitize(speaker), 64),
            Text = textClean,
            IsSelf = self,
            At = Utc(now),
            Attended = attend,
        }, Json);

        var tmp = path + "." + Guid.NewGuid().ToString("N") + ".tmp";
        try
        {
            using (var fs = new FileStream(tmp, FileMode.CreateNew, FileAccess.Write, FileShare.None))
            {
                fs.Write(payload, 0, payload.Length);
                fs.Flush(true);
            }

            try
            {
                File.Move(tmp, path, false);
                return true;
            }
            catch (IOException) when (File.Exists(path))
            {
                return false;
            }
        }
        finally
        {
            try
            {
                if (File.Exists(tmp))
                {
                    File.Delete(tmp);
                }
            }
            catch (IOException)
            {
            }
            catch (UnauthorizedAccessException)
            {
            }
        }
    }

    private MemoryState Load(string scopeKey, DateTimeOffset now)
    {
        var dir = Path.Combine(this.root, "memory", ActiveDir);
        Directory.CreateDirectory(dir);
        var path = Path.Combine(dir, ShortHash("active|" + scopeKey) + ".json");
        if (!File.Exists(path))
        {
            return new MemoryState();
        }

        byte[] bytes;
        try
        {
            bytes = File.ReadAllBytes(path);
        }
        catch (IOException ex)
        {
            throw new IOException("Memory active card could not be read (scope hash " + ShortHash(scopeKey) + ").", ex);
        }

        MemoryState? state;
        try
        {
            using var document = JsonDocument.Parse(bytes);
            PersonalDataSchema.Validate(document.RootElement);
            state = document.RootElement.Deserialize<MemoryState>(JsonRead);
        }
            catch (JsonException ex)
        {
            throw new InvalidDataException("Memory active card is corrupt (scope hash " + ShortHash(scopeKey) + "); it was left untouched.", ex);
        }

        if (state is null || state.Revision < 0 || state.Notes is null || state.Recent is null || state.Intents is null || state.Forgotten is null)
        {
            throw new InvalidDataException("Memory active card is invalid (scope hash " + ShortHash(scopeKey) + "); it was left untouched.");
        }

        if (state.Notes.Any(n => state.Forgotten.Contains(n.Id)))
        {
            state.Notes.RemoveAll(n => state.Forgotten.Contains(n.Id));
        }

        return state;
    }

    private void Save(string scopeKey, MemoryState state)
    {
        var dir = Path.Combine(this.root, "memory", ActiveDir);
        Directory.CreateDirectory(dir);
        var path = Path.Combine(dir, ShortHash("active|" + scopeKey) + ".json");
        PersonalDataSchema.RequireWritable(path);
        var bytes = JsonSerializer.SerializeToUtf8Bytes(state, Json);
        var tmp = path + "." + Guid.NewGuid().ToString("N") + ".tmp";
        try
        {
            using (var fs = new FileStream(tmp, FileMode.CreateNew, FileAccess.Write, FileShare.None))
            {
                fs.Write(bytes, 0, bytes.Length);
                fs.Flush(true);
            }

            File.Move(tmp, path, true);
        }
        finally
        {
            try
            {
                if (File.Exists(tmp))
                {
                    File.Delete(tmp);
                }
            }
            catch (IOException)
            {
            }
            catch (UnauthorizedAccessException)
            {
            }
        }
    }

    private static string NormalizeNote(string raw)
    {
        var text = raw.Trim();
        var cut = text.IndexOfAny(new[] { '。', '！', '？', '!', '?', '\n', '\r' });
        if (cut >= 0)
        {
            text = text.Substring(0, cut);
        }

        text = text.Trim('，', ',', '、', ';', '；', ':', '：', ' ', '~', '～', '"', '“', '”', '\'');
        return Clamp(text, MaxNoteLength);
    }

    private static string KindFor(string text)
    {
        if (text.StartsWith("我喜欢", StringComparison.Ordinal) || text.Contains("喜欢", StringComparison.Ordinal))
        {
            return "preference";
        }

        if (text.StartsWith("我叫", StringComparison.Ordinal) || text.StartsWith("我在", StringComparison.Ordinal))
        {
            return "fact";
        }

        if (text.Contains("打算", StringComparison.Ordinal) || text.Contains("准备", StringComparison.Ordinal)
            || text.Contains("计划", StringComparison.Ordinal) || text.Contains("下次", StringComparison.Ordinal))
        {
            return "plan";
        }

        return "note";
    }

    private static string NormalizeKind(string? kind)
    {
        var k = (kind ?? string.Empty).Trim().ToLowerInvariant();
        return k is "preference" or "fact" or "plan" or "note" ? k : "note";
    }

    private static int IndexOfAny(string text, string[] needles)
    {
        var best = -1;
        foreach (var needle in needles)
        {
            var idx = text.IndexOf(needle, StringComparison.Ordinal);
            if (idx >= 0 && (best < 0 || idx < best))
            {
                best = idx;
            }
        }

        return best;
    }

    private static string RequireKey(string value, string name)
    {
        if (string.IsNullOrWhiteSpace(value))
        {
            throw new ArgumentException(name + " must be a non-empty identifier.", name);
        }

        return value.Trim();
    }

    private static string Clamp(string? value, int max)
    {
        var v = (value ?? string.Empty).Trim();
        return v.Length <= max ? v : v.Substring(0, max);
    }

    private static DateTimeOffset Utc(DateTimeOffset value) => value.ToUniversalTime();

    private static string ShortHash(string input)
    {
        var bytes = SHA256.HashData(Encoding.UTF8.GetBytes(Scheme + "\n" + input));
        return Convert.ToHexString(bytes.AsSpan(0, 16)).ToLowerInvariant();
    }

    private sealed class MemoryState
    {
        [JsonPropertyName("schemaVersion")] public int SchemaVersion { get; set; } = PersonalDataSchema.Current;
        [JsonExtensionData] public Dictionary<string, JsonElement>? ExtensionData { get; set; }
        public int Revision { get; set; }
        public List<NoteState> Notes { get; set; } = new();
        public List<LineState> Recent { get; set; } = new();
        public List<IntentState> Intents { get; set; } = new();
        public List<string> Forgotten { get; set; } = new();
        public string? Cue { get; set; }
        public DateTimeOffset? CueAt { get; set; }
        public DateTimeOffset? LastInteraction { get; set; }
    }

    private sealed class NoteState
    {
        [JsonExtensionData] public Dictionary<string, JsonElement>? ExtensionData { get; set; }
        public string Id { get; set; } = string.Empty;
        public string Text { get; set; } = string.Empty;
        public string Kind { get; set; } = "note";
        public string SourceId { get; set; } = string.Empty;
        public DateTimeOffset UpdatedAt { get; set; }
        public DateTimeOffset TouchedAt { get; set; }
        public double Base { get; set; }
    }

    private sealed class LineState
    {
        [JsonExtensionData] public Dictionary<string, JsonElement>? ExtensionData { get; set; }
        public string Id { get; set; } = string.Empty;
        public string Speaker { get; set; } = string.Empty;
        public string Text { get; set; } = string.Empty;
        public bool IsSelf { get; set; }
        public DateTimeOffset At { get; set; }
    }

    private sealed class IntentState
    {
        [JsonExtensionData] public Dictionary<string, JsonElement>? ExtensionData { get; set; }
        public string Id { get; set; } = string.Empty;
        public string Kind { get; set; } = "share";
        public string Text { get; set; } = string.Empty;
        public string SourceId { get; set; } = string.Empty;
        public DateTimeOffset CreatedAt { get; set; }
        public string[] NoteIds { get; set; } = Array.Empty<string>();
    }

    private sealed class ArchivedEvent
    {
        public string Scheme { get; set; } = string.Empty;
        public string ScopeHash { get; set; } = string.Empty;
        public string EventHash { get; set; } = string.Empty;
        public string SourceId {get;set;} = string.Empty;
        public string Speaker { get; set; } = string.Empty;
        public string Text { get; set; } = string.Empty;
        public bool IsSelf { get; set; }
        public DateTimeOffset At { get; set; }
        public bool Attended { get; set; }
    }
}
