using System.Security.Cryptography;
using System.Text.Json;
using System.Text.Json.Serialization;

namespace QPet.Core;

public sealed record PetSettings
{
    [JsonExtensionData] public Dictionary<string, JsonElement>? ExtensionData { get; init; }
    public string Theme { get; init; } = "deep";
    public bool FollowPointer { get; init; } = true;
    public bool ReducedMotion { get; init; }
    public bool IdleGestures { get; init; } = true;
    public bool WatchCodex { get; init; } = true;
    public bool VoiceEnabled { get; init; }
    public int Volume { get; init; } = 35;
    public TimeOnly QuietStart { get; init; } = new(22, 0);
    public TimeOnly QuietEnd { get; init; } = new(8, 0);
    public bool BalanceEnabled { get; init; }
    public bool ShowAmounts { get; init; }
    public string BalanceEndpoint { get; init; } = "http://127.0.0.1:3020/balance";
    public decimal LowBalance { get; init; } = 5m;
    public bool UseCubism { get; init; }

    public bool AllowsSpeech(TimeOnly now) =>
        VoiceEnabled && Volume > 0 && !InQuietHours(now, QuietStart, QuietEnd);

    public static bool InQuietHours(TimeOnly now, TimeOnly start, TimeOnly end) =>
        start < end ? now >= start && now < end : start > end && (now >= start || now < end);

    public PetSettings Normalize() => this with
    {
        Theme = Theme == "light" ? "light" : "deep",
        Volume = Math.Clamp(Volume, 0, 100),
        LowBalance = Math.Clamp(LowBalance, 0, 1_000_000),
        BalanceEndpoint = BillingClient.TryGetEndpoint(BalanceEndpoint, out var endpoint)
            ? endpoint.AbsoluteUri : new PetSettings().BalanceEndpoint,
    };
}

public enum CareAction { Pat, Feed, CheckIn }

public sealed record DiaryEntry(DateTimeOffset At, CareAction Action, int Experience)
{
    [JsonExtensionData] public Dictionary<string, JsonElement>? ExtensionData { get; init; }
}
public sealed record Achievement(string Name, string Requirement, bool Unlocked);
public sealed record CareResult(PetGrowth Growth, bool Accepted, string Text);

public sealed record PetGrowth
{
    [JsonExtensionData] public Dictionary<string, JsonElement>? ExtensionData { get; init; }
    public int Experience { get; init; }
    public int Pats { get; init; }
    public int Feeds { get; init; }
    public int CheckIns { get; init; }
    public int Streak { get; init; }
    public DateOnly? LastCheckIn { get; init; }
    public DateOnly? LastFeedDay { get; init; }
    public int FeedsOnLastDay { get; init; }
    public DateTimeOffset? LastPat { get; init; }
    public DiaryEntry[] Diary { get; init; } = [];
    [JsonIgnore] public int Level => (Experience / 30) + 1;

    [JsonIgnore]
    public IReadOnlyList<Achievement> Achievements =>
    [
        new("初见", "第一次摸头", Pats >= 1),
        new("开饭啦", "累计投喂 5 次", Feeds >= 5),
        new("潮汐习惯", "连续签到 3 天", Math.Max(Streak, BestStreak) >= 3),
        new("鲸鱼搭档", "一起升到 5 级", Level >= 5),
    ];

    // Persist the highest streak separately from the retention-limited diary.
    public int BestStreak { get; init; }

    public CareResult Apply(CareAction action, DateTimeOffset now)
    {
        var day = DateOnly.FromDateTime(now.DateTime);
        PetGrowth updated;
        int experience;
        string text;
        switch (action)
        {
            case CareAction.Pat:
                if (LastPat is { } last && now < last.AddSeconds(12))
                    return new(this, false, "Q-PET蹭了蹭你的手。");
                experience = 2;
                updated = this with { Pats = Pats + 1, LastPat = now };
                text = "喜欢你的摸摸。";
                break;
            case CareAction.Feed:
                if (LastFeedDay is { } fed && fed > day || LastFeedDay == day && FeedsOnLastDay >= 3)
                    return new(this, false, "今天的小鱼干够啦。");
                experience = 5;
                updated = this with
                {
                    Feeds = Feeds + 1,
                    LastFeedDay = day,
                    FeedsOnLastDay = LastFeedDay == day ? FeedsOnLastDay + 1 : 1,
                };
                text = "小鱼干已收到。";
                break;
            case CareAction.CheckIn:
                if (LastCheckIn is { } checkedIn && checkedIn >= day)
                    return new(this, false, "今天已经见过面啦。");
                experience = 10;
                var streak = LastCheckIn?.DayNumber == day.DayNumber - 1 ? Streak + 1 : 1;
                updated = this with
                {
                    CheckIns = CheckIns + 1,
                    LastCheckIn = day,
                    Streak = streak,
                    BestStreak = Math.Max(BestStreak, streak),
                };
                text = streak > 1 ? $"连续签到 {streak} 天。" : "今天也一起开工。";
                break;
            default:
                throw new ArgumentOutOfRangeException(nameof(action));
        }

        updated = updated with
        {
            Experience = Experience + experience,
            Diary = [new(now, action, experience), .. Diary.Take(179)],
        };
        return new(updated, true, text);
    }
}

public sealed record PetData(PetSettings Settings, PetGrowth Growth)
{
    public int SchemaVersion { get; init; } = PersonalDataSchema.Current;
    [JsonExtensionData] public Dictionary<string, JsonElement>? ExtensionData { get; init; }
    public static PetData Default { get; } = new(new(), new());
}

public sealed class PetStore(string directory)
{
    private static readonly JsonSerializerOptions Json = new(JsonSerializerDefaults.Web) { WriteIndented = true };
    private readonly string path = Path.Combine(directory, "pet-state.json");
    public string? LoadNotice { get; private set; }

    public PetData Load()
    {
        if (!File.Exists(path))
            return PetData.Default;
        try
        {
            var data = PersonalDataSchema.Read<PetData>(path, Json, 1024 * 1024);
            if (data.Settings is null || data.Growth is null || data.Growth.Diary is null ||
                data.Growth.Experience < 0 || data.Growth.Diary.Length > 180 ||
                data.Growth.Diary.Any(entry => entry is null || !Enum.IsDefined(entry.Action)))
                throw new JsonException("Invalid pet state.");
            return data with { Settings = data.Settings.Normalize() };
        }
        catch (Exception ex) when (ex is JsonException or IOException or InvalidDataException or UnauthorizedAccessException)
        {
            LoadNotice = "本地存档无法读取。修复或移走该文件后重启，即可恢复保存。";
            return PetData.Default;
        }
    }

    private void BackupLegacyStateBeforeMigration(int limit)
    {
        if (!File.Exists(path) || !PersonalDataSchema.IsLegacyFile(path, limit))
            return;

        var original = File.ReadAllBytes(path);
        var hash = Convert.ToHexString(SHA256.HashData(original)).ToLowerInvariant();
        var backup = path + ".legacy-" + hash[..16] + ".bak";
        if (File.Exists(backup))
        {
            if (!File.ReadAllBytes(backup).AsSpan().SequenceEqual(original))
                throw new IOException("现有存档迁移备份与原文件哈希不匹配，已停止覆盖。");
            return;
        }

        var temporary = Path.Combine(directory, $"pet-state-backup-{Guid.NewGuid():N}.tmp");
        try
        {
            using (var output = new FileStream(temporary, FileMode.CreateNew, FileAccess.Write, FileShare.None,
                4096, FileOptions.WriteThrough))
            {
                output.Write(original);
                output.Flush(flushToDisk: true);
            }
            try
            {
                File.Move(temporary, backup, overwrite: false);
            }
            catch (IOException) when (File.Exists(backup))
            {
                if (!File.ReadAllBytes(backup).AsSpan().SequenceEqual(original))
                    throw new IOException("并发创建的存档迁移备份内容不匹配，已停止覆盖。");
            }
        }
        finally
        {
            if (File.Exists(temporary)) File.Delete(temporary);
        }
    }

    public void Save(PetData data)
    {
        if (LoadNotice is not null)
            throw new IOException(LoadNotice);
        if (data.SchemaVersion != PersonalDataSchema.Current)
            throw new InvalidDataException("个人数据版本不受支持，请保留原文件并使用兼容版本。");
        PersonalDataSchema.RequireWritable(path, 1024 * 1024);
        Directory.CreateDirectory(directory);
        BackupLegacyStateBeforeMigration(1024 * 1024);
        var temporary = Path.Combine(directory, $"pet-state-{Guid.NewGuid():N}.tmp");
        try
        {
            using (var output = new FileStream(temporary, FileMode.CreateNew, FileAccess.Write, FileShare.None))
            {
                JsonSerializer.Serialize(output, data, Json);
                output.Flush(flushToDisk: true);
            }
            File.Move(temporary, path, overwrite: true);
        }
        finally
        {
            File.Delete(temporary);
        }
    }
}
