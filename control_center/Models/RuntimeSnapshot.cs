using System.Text.Json.Serialization;

namespace ControlCenter.Models;

/// <summary>
/// Espejo C# del RuntimeSnapshot que emite el bot vía WebSocket (stream "snapshot").
/// Campos opcionales con ? para tolerar snapshots parciales.
/// </summary>
public sealed class RuntimeSnapshot
{
    [JsonPropertyName("type")]
    public string Type { get; init; } = "bot.snapshot";

    [JsonPropertyName("ts")]
    public double Ts { get; init; }

    // ── Bot ─────────────────────────────────────────────────────────────
    [JsonPropertyName("bot_state")]
    public string BotState { get; init; } = "idle";

    [JsonPropertyName("bot_mode")]
    public string BotMode { get; init; } = "farming";

    [JsonPropertyName("paused")]
    public bool Paused { get; init; }

    [JsonPropertyName("actor_id")]
    public string? ActorId { get; init; }

    // ── Char ─────────────────────────────────────────────────────────────
    [JsonPropertyName("hp")]
    public int Hp { get; init; }

    [JsonPropertyName("hp_max")]
    public int HpMax { get; init; }

    [JsonPropertyName("pa")]
    public int Pa { get; init; }

    [JsonPropertyName("pm")]
    public int Pm { get; init; }

    [JsonPropertyName("pods_current")]
    public int PodsCurrent { get; init; }

    [JsonPropertyName("pods_max")]
    public int PodsMax { get; init; }

    // ── Map ──────────────────────────────────────────────────────────────
    [JsonPropertyName("map_id")]
    public int MapId { get; init; }

    [JsonPropertyName("map_coords")]
    public string MapCoords { get; init; } = "";

    // ── Combat ───────────────────────────────────────────────────────────
    [JsonPropertyName("in_combat")]
    public bool InCombat { get; init; }

    [JsonPropertyName("my_turn")]
    public bool MyTurn { get; init; }

    [JsonPropertyName("my_cell")]
    public int? MyCell { get; init; }

    [JsonPropertyName("turn_number")]
    public int TurnNumber { get; init; }

    [JsonPropertyName("spell_cooldowns")]
    public Dictionary<string, int>? SpellCooldowns { get; init; }

    // ── Stats ────────────────────────────────────────────────────────────
    [JsonPropertyName("fights_total")]
    public int FightsTotal { get; init; }

    [JsonPropertyName("fights_per_hour")]
    public double FightsPerHour { get; init; }

    [JsonPropertyName("gather_total")]
    public int GatherTotal { get; init; }

    [JsonPropertyName("gather_per_hour")]
    public double GatherPerHour { get; init; }

    [JsonPropertyName("kamas_delta")]
    public int KamasDelta { get; init; }

    [JsonPropertyName("xp_delta")]
    public long XpDelta { get; init; }

    [JsonPropertyName("session_start")]
    public double SessionStart { get; init; }

    [JsonPropertyName("uptime_seconds")]
    public double UptimeSeconds { get; init; }

    // Sniffer
    [JsonPropertyName("sniffer_running")]
    public bool SnifferRunning { get; init; }

    [JsonPropertyName("sniffer_packets_captured")]
    public int SnifferPacketsCaptured { get; init; }

    [JsonPropertyName("sniffer_events_emitted")]
    public int SnifferEventsEmitted { get; init; }

    [JsonPropertyName("sniffer_last_event_ts")]
    public double SnifferLastEventTs { get; init; }

    [JsonPropertyName("sniffer_last_packet_type")]
    public string SnifferLastPacketType { get; init; } = "";

    [JsonPropertyName("sniffer_actor_id")]
    public string SnifferActorId { get; init; } = "";

    [JsonPropertyName("sniffer_error")]
    public string SnifferError { get; init; } = "";

    [JsonPropertyName("sniffer_recent_events")]
    public List<SnifferEventInfo> SnifferRecentEvents { get; init; } = [];

    // ── Helpers ──────────────────────────────────────────────────────────
    public double PodsPct => PodsMax > 0 ? (double)PodsCurrent / PodsMax * 100.0 : 0.0;
    public double HpPct   => HpMax > 0   ? (double)Hp / HpMax * 100.0             : 0.0;

    public TimeSpan Uptime => TimeSpan.FromSeconds(UptimeSeconds);
}

public sealed class SnifferEventInfo
{
    [JsonPropertyName("ts")]
    public double Ts { get; init; }

    [JsonPropertyName("event_type")]
    public string EventType { get; init; } = "";

    [JsonPropertyName("summary")]
    public string Summary { get; init; } = "";

    public string FormattedTime
        => Ts > 0
            ? DateTimeOffset.FromUnixTimeMilliseconds((long)(Ts * 1000)).LocalDateTime.ToString("HH:mm:ss")
            : "";
}
