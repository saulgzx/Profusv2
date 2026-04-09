using System.Text.Json.Serialization;

namespace ControlCenter.Models;

/// <summary>
/// Línea de log emitida por el bot (stream "log").
/// </summary>
public sealed class LogLine
{
    [JsonPropertyName("type")]
    public string Type { get; init; } = "bot.log";

    [JsonPropertyName("ts")]
    public double Ts { get; init; }

    [JsonPropertyName("level")]
    public string Level { get; init; } = "INFO";

    [JsonPropertyName("tag")]
    public string Tag { get; init; } = "";

    [JsonPropertyName("message")]
    public string Message { get; init; } = "";

    // ── Computed ──────────────────────────────────────────────────────────
    public DateTime Timestamp => DateTimeOffset.FromUnixTimeMilliseconds((long)(Ts * 1000)).LocalDateTime;

    public string FormattedTime => Timestamp.ToString("HH:mm:ss");

    public LogLevel ParsedLevel => Level.ToUpperInvariant() switch
    {
        "DEBUG" => LogLevel.Debug,
        "WARNING" or "WARN" => LogLevel.Warning,
        "ERROR" or "CRITICAL" => LogLevel.Error,
        _ => LogLevel.Info,
    };
}

public enum LogLevel { Debug, Info, Warning, Error }

/// <summary>
/// Mensaje WS genérico para detectar el tipo antes de deserializar.
/// </summary>
public sealed class WsEnvelope
{
    [JsonPropertyName("type")]
    public string Type { get; init; } = "";
}

/// <summary>
/// Comando enviado al bot desde el Control Center.
/// </summary>
public sealed class BotCommand
{
    [JsonPropertyName("type")]
    public string Type { get; init; } = "command";

    [JsonPropertyName("command")]
    public string Command { get; init; } = "";

    [JsonPropertyName("payload")]
    public Dictionary<string, object>? Payload { get; init; }
}
