using System.Runtime.InteropServices;

namespace QPet;

// One stable personal home; retained builds/desktop entries bootstrap the active
// suite's immutable program generation without moving the user's data.
// Q_PET_HOME wins over the legacy AppData location. Q_PET_DATA_DIR remains a
// test/compatibility override for the panel data subtree only.
internal static class AppPaths
{
    internal static string Home
    {
        get
        {
            var configured = Environment.GetEnvironmentVariable("Q_PET_HOME");
            if (!string.IsNullOrWhiteSpace(configured)) return SafeDirectory(configured);
            if (OperatingSystem.IsWindows())
                return Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "Q-PET");
            var fallback = Environment.GetEnvironmentVariable("HOME") ?? AppContext.BaseDirectory;
            return Path.Combine(fallback, ".qpet");
        }
    }

    internal static string Data => Environment.GetEnvironmentVariable("Q_PET_DATA_DIR") is { Length: > 0 } value
        ? SafeDirectory(value)
        : Home;

    internal static string Desktop => ProgramGeneration.Resolve(Home, verifyFiles: false)?.Desktop ?? Path.Combine(Home, "desktop");
    internal static string Builds => Path.Combine(Home, "builds");

    internal static string SafeDirectory(string path)
    {
        if (!Path.IsPathFullyQualified(path) || path.IndexOfAny(['\r', '\n', '\0']) >= 0)
            throw new InvalidDataException("Q-PET 数据目录无效。");
        return Path.TrimEndingDirectorySeparator(Path.GetFullPath(path));
    }
}
