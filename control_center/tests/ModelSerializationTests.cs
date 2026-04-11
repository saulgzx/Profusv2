using ControlCenter.Models;
using System.Text.Json;
using Xunit;

namespace ControlCenter.Tests;

public class RuntimeSnapshotTests
{
    private static readonly JsonSerializerOptions _opts = new() { PropertyNameCaseInsensitive = true };

    [Fact]
    public void Deserializes_Flat_Snapshot_From_Bot()
    {
        var json = """
        {
          "type": "bot.snapshot",
          "ts": 1712345678.123,
          "bot_state": "scan",
          "bot_mode": "FARMING",
          "paused": false,
          "actor_id": "12345",
          "hp": 450, "hp_max": 500,
          "pa": 6, "pm": 3,
          "pods_current": 1800, "pods_max": 3000,
          "map_id": 673, "map_coords": "5,-17",
          "in_combat": false, "my_turn": false,
          "turn_number": 0,
          "spell_cooldowns": { "197": 3, "189": 1 },
          "fights_total": 42, "fights_per_hour": 12.3,
          "gather_total": 318, "gather_per_hour": 89.4,
          "kamas_delta": 18500, "xp_delta": 2300000,
          "session_start": 1712345000.0, "uptime_seconds": 678.0,
          "sniffer_running": true,
          "sniffer_packets_captured": 120,
          "sniffer_events_emitted": 44,
          "sniffer_last_packet_type": "turn_start",
          "sniffer_actor_id": "12345",
          "sniffer_recent_events": [
            { "ts": 1712345678.1, "event_type": "turn_start", "summary": "actor=12345" }
          ]
        }
        """;

        var snap = JsonSerializer.Deserialize<RuntimeSnapshot>(json, _opts)!;

        Assert.Equal("scan",    snap.BotState);
        Assert.Equal("FARMING", snap.BotMode);
        Assert.False(snap.Paused);
        Assert.Equal("12345",   snap.ActorId);
        Assert.Equal(450,       snap.Hp);
        Assert.Equal(500,       snap.HpMax);
        Assert.Equal(6,         snap.Pa);
        Assert.Equal(3,         snap.Pm);
        Assert.Equal(1800,      snap.PodsCurrent);
        Assert.Equal(3000,      snap.PodsMax);
        Assert.Equal(673,       snap.MapId);
        Assert.Equal("5,-17",   snap.MapCoords);
        Assert.False(snap.InCombat);
        Assert.Equal(42,        snap.FightsTotal);
        Assert.Equal(18500,     snap.KamasDelta);
        Assert.Equal(2300000L,  snap.XpDelta);
        Assert.True(snap.SnifferRunning);
        Assert.Equal(120, snap.SnifferPacketsCaptured);
        Assert.Equal("turn_start", snap.SnifferLastPacketType);
        Assert.Single(snap.SnifferRecentEvents);
    }

    [Fact]
    public void SpellCooldowns_Deserialized_Correctly()
    {
        var json = """
        { "spell_cooldowns": { "197": 3, "189": 1, "183": 0 } }
        """;
        var snap = JsonSerializer.Deserialize<RuntimeSnapshot>(json, _opts)!;
        Assert.NotNull(snap.SpellCooldowns);
        Assert.Equal(3, snap.SpellCooldowns["197"]);
        Assert.Equal(1, snap.SpellCooldowns["189"]);
        Assert.Equal(0, snap.SpellCooldowns["183"]);
    }

    [Fact]
    public void SpellCooldowns_Null_When_Missing()
    {
        var snap = JsonSerializer.Deserialize<RuntimeSnapshot>("{}", _opts)!;
        Assert.Null(snap.SpellCooldowns);
    }

    [Fact]
    public void PodsPct_Calculated_Correctly()
    {
        var snap = JsonSerializer.Deserialize<RuntimeSnapshot>(
            """{"pods_current":1800,"pods_max":3000}""", _opts)!;
        Assert.Equal(60.0, snap.PodsPct, precision: 2);
    }

    [Fact]
    public void PodsPct_Zero_When_PodsMax_Zero()
    {
        var snap = JsonSerializer.Deserialize<RuntimeSnapshot>(
            """{"pods_current":100,"pods_max":0}""", _opts)!;
        Assert.Equal(0.0, snap.PodsPct);
    }

    [Fact]
    public void HpPct_Calculated_Correctly()
    {
        var snap = JsonSerializer.Deserialize<RuntimeSnapshot>(
            """{"hp":450,"hp_max":500}""", _opts)!;
        Assert.Equal(90.0, snap.HpPct, precision: 2);
    }

    [Fact]
    public void Uptime_Converts_Seconds_To_TimeSpan()
    {
        var snap = JsonSerializer.Deserialize<RuntimeSnapshot>(
            """{"uptime_seconds":3661.0}""", _opts)!;
        Assert.Equal(TimeSpan.FromSeconds(3661), snap.Uptime);
    }

    [Fact]
    public void Missing_Fields_Use_Defaults()
    {
        var snap = JsonSerializer.Deserialize<RuntimeSnapshot>("{}", _opts)!;
        Assert.Equal("idle", snap.BotState);
        Assert.Equal("farming", snap.BotMode);
        Assert.Equal(0, snap.Hp);
        Assert.Equal("", snap.MapCoords);
    }
}

public class LiveMapSnapshotTests
{
    private static readonly JsonSerializerOptions _opts = new() { PropertyNameCaseInsensitive = true };

    [Fact]
    public void Deserializes_With_Fighters_And_Resources()
    {
        var json = """
        {
          "type": "grid.livemap_snapshot",
          "ts": 1712345678.0,
          "map_id": 673,
          "grid_score": 3,
          "origin": [100.0, 200.0],
          "fighters": [
            { "actor_id": "12345", "team_id": 0, "cell_id": 185, "screen_xy": [512, 300], "hp": 450, "is_alive": true },
            { "actor_id": "99",    "team_id": 1, "cell_id": 301, "screen_xy": [640, 380], "hp": 200, "is_alive": true }
          ],
          "resources": [
            { "cell_id": 100, "resource_name": "Trigo", "screen_xy": [320, 260], "available": true }
          ],
          "slopes": { "col_x": -357.43, "col_y": 18.0, "row_x": -321.0, "row_y": 54.0 }
        }
        """;

        var snap = JsonSerializer.Deserialize<LiveMapSnapshot>(json, _opts)!;

        Assert.Equal(673,  snap.MapId);
        Assert.Equal(3,    snap.GridScore);
        Assert.Equal(2,    snap.Fighters.Count);
        Assert.Equal(1,    snap.Resources.Count);

        var pj = snap.Fighters[0];
        Assert.Equal("12345", pj.ActorId);
        Assert.Equal(0,       pj.TeamId);
        Assert.Equal(185,     pj.CellId);
        Assert.Equal(450,     pj.Hp);
        Assert.True(pj.IsAlive);

        var res = snap.Resources[0];
        Assert.Equal("Trigo", res.ResourceName);
        Assert.True(res.Available);
    }

    [Fact]
    public void Empty_Fighters_And_Resources_By_Default()
    {
        var snap = JsonSerializer.Deserialize<LiveMapSnapshot>("{}", _opts)!;
        Assert.Empty(snap.Fighters);
        Assert.Empty(snap.Resources);
    }

    [Fact]
    public void FighterInfo_IsPlayer_Defaults_False()
    {
        var snap = JsonSerializer.Deserialize<LiveMapSnapshot>(
            """{"fighters":[{"actor_id":"1"}]}""", _opts)!;
        Assert.False(snap.Fighters[0].IsPlayer);
    }

    [Fact]
    public void SlopeInfo_Deserialized_Correctly()
    {
        var snap = JsonSerializer.Deserialize<LiveMapSnapshot>(
            """{"slopes":{"col_x":-357.43,"col_y":18.0,"row_x":-321.0,"row_y":54.0}}""", _opts)!;
        Assert.NotNull(snap.Slopes);
        Assert.Equal(-357.43, snap.Slopes.ColX, precision: 2);
        Assert.Equal(18.0,    snap.Slopes.ColY);
    }
}

public class RouteModelTests
{
    private static readonly JsonSerializerOptions _opts = new()
    {
        WriteIndented = false,
        PropertyNameCaseInsensitive = true,
    };

    [Fact]
    public void Json_Round_Trip_Preserves_Data()
    {
        var route = new RouteModel
        {
            Name = "Trool Farming",
            Version = "2.0",
            Mode = "resource",
            Maps =
            [
                new RouteMapNode { MapId = 673, Coords = "5,-17", Label = "Trool" },
                new RouteMapNode { MapId = 674, Coords = "6,-17", Label = "Trool 2" },
            ],
        };

        var json  = JsonSerializer.Serialize(route, _opts);
        var back  = JsonSerializer.Deserialize<RouteModel>(json, _opts)!;

        Assert.Equal("Trool Farming", back.Name);
        Assert.Equal("2.0",          back.Version);
        Assert.Equal("resource",     back.Mode);
        Assert.Equal(2,              back.Maps.Count);
        Assert.Equal(673,            back.Maps[0].MapId);
        Assert.Equal("5,-17",        back.Maps[0].Coords);
    }

    [Fact]
    public void Empty_Route_Defaults()
    {
        var route = new RouteModel();
        Assert.Equal("", route.Name);
        Assert.Equal("2.0", route.Version);
        Assert.Empty(route.Maps);
    }
}
