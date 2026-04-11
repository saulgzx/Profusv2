using System.IO;
using System.Text.Json;
using System.Text.Json.Serialization;

namespace ControlCenter.Services;

/// <summary>
/// Persiste la configuración del Control Center en %AppData%\Profus\settings.json.
/// Incluye host/port del WS, rutas recientes, preferencias de UI.
/// </summary>
public sealed class ConfigService
{
    private static readonly string ConfigPath = Path.Combine(
        Environment.GetFolderPath(Environment.SpecialFolder.ApplicationData),
        "Profus", "settings.json");

    private static readonly JsonSerializerOptions _opts = new()
    {
        WriteIndented = true,
        DefaultIgnoreCondition = JsonIgnoreCondition.WhenWritingNull,
    };

    public AppSettings Settings { get; private set; } = new();

    public ConfigService()
    {
        Load();
    }

    public void Load()
    {
        try
        {
            if (!File.Exists(ConfigPath)) return;
            var json = File.ReadAllText(ConfigPath);
            Settings = JsonSerializer.Deserialize<AppSettings>(json, _opts) ?? new();
        }
        catch
        {
            Settings = new();
        }
    }

    public void Save()
    {
        try
        {
            Directory.CreateDirectory(Path.GetDirectoryName(ConfigPath)!);
            var json = JsonSerializer.Serialize(Settings, _opts);
            File.WriteAllText(ConfigPath, json);
        }
        catch
        {
            // No reventar la app si no se puede guardar
        }
    }
}

public sealed class AppSettings
{
    [JsonPropertyName("host")]
    public string Host { get; set; } = "localhost";

    [JsonPropertyName("port")]
    public int Port { get; set; } = 8765;

    [JsonPropertyName("token")]
    public string Token { get; set; } = "";

    [JsonPropertyName("auto_connect")]
    public bool AutoConnect { get; set; } = true;

    [JsonPropertyName("recent_routes")]
    public List<string> RecentRoutes { get; set; } = [];

    [JsonPropertyName("log_max_lines")]
    public int LogMaxLines { get; set; } = 1000;

    [JsonPropertyName("livemap_zoom")]
    public double LiveMapZoom { get; set; } = 1.0;

    [JsonPropertyName("routes_dir")]
    public string RoutesDir { get; set; } = "";

    [JsonPropertyName("mob_database")]
    public Dictionary<string, string> MobDatabase { get; set; } = [];

    [JsonPropertyName("player_database")]
    public Dictionary<string, PlayerDatabaseEntry> PlayerDatabase { get; set; } = [];
}

public sealed class PlayerDatabaseEntry
{
    [JsonPropertyName("name")]
    public string Name { get; set; } = "";

    [JsonPropertyName("enabled")]
    public bool Enabled { get; set; } = true;
}
