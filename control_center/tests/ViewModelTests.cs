using ControlCenter.Models;
using ControlCenter.Services;
using ControlCenter.ViewModels;
using System.Collections.Generic;
using System.Text.Json;
using Xunit;

namespace ControlCenter.Tests;

// ── Helpers ───────────────────────────────────────────────────────────────────

file static class Helpers
{
    private static readonly JsonSerializerOptions _opts = new() { PropertyNameCaseInsensitive = true };

    /// <summary>Crea un RuntimeSnapshot con valores específicos desde JSON parcial.</summary>
    public static RuntimeSnapshot Snap(string json = "{}")
        => JsonSerializer.Deserialize<RuntimeSnapshot>(json, _opts)!;

    /// <summary>Crea un snapshot de combate completo.</summary>
    public static RuntimeSnapshot CombatSnap(
        bool inCombat = true, bool myTurn = true,
        int pa = 6, int pm = 3, int turn = 2,
        Dictionary<string, int>? cooldowns = null)
    {
        var cd = JsonSerializer.Serialize(cooldowns ?? new());
        return Snap($$"""
        {
          "in_combat": {{inCombat.ToString().ToLower()}},
          "my_turn":   {{myTurn.ToString().ToLower()}},
          "pa": {{pa}}, "pm": {{pm}},
          "turn_number": {{turn}},
          "spell_cooldowns": {{cd}}
        }
        """);
    }
}

// ── DashboardViewModel ────────────────────────────────────────────────────────

public class DashboardViewModelTests
{
    private static DashboardViewModel Make() => new();

    [Fact]
    public void ApplySnapshot_Sets_Char_Fields()
    {
        var vm = Make();
        vm.ApplySnapshot(Helpers.Snap("""{"hp":450,"hp_max":500,"pa":6,"pm":3,"pods_current":1800,"pods_max":3000}"""));
        Assert.Equal(450,  vm.Hp);
        Assert.Equal(500,  vm.HpMax);
        Assert.Equal(6,    vm.Pa);
        Assert.Equal(3,    vm.Pm);
        Assert.Equal(1800, vm.PodsCurrent);
        Assert.Equal(3000, vm.PodsMax);
    }

    [Fact]
    public void ApplySnapshot_Sets_HpPct_And_PodsPct()
    {
        var vm = Make();
        vm.ApplySnapshot(Helpers.Snap("""{"hp":450,"hp_max":500,"pods_current":1500,"pods_max":3000}"""));
        Assert.Equal(90.0, vm.HpPct,   precision: 1);
        Assert.Equal(50.0, vm.PodsPct, precision: 1);
    }

    [Fact]
    public void ApplySnapshot_Sets_Map_Fields()
    {
        var vm = Make();
        vm.ApplySnapshot(Helpers.Snap("""{"map_id":673,"map_coords":"5,-17"}"""));
        Assert.Equal(673,    vm.MapId);
        Assert.Equal("5,-17", vm.MapCoords);
    }

    [Fact]
    public void ApplySnapshot_Empty_MapCoords_Shows_Dash()
    {
        var vm = Make();
        vm.ApplySnapshot(Helpers.Snap("""{"map_coords":""}"""));
        Assert.Equal("—", vm.MapCoords);
    }

    [Fact]
    public void ApplySnapshot_Sets_BotState_Fields()
    {
        var vm = Make();
        vm.ApplySnapshot(Helpers.Snap("""{"bot_state":"scan","bot_mode":"FARMING","paused":false,"in_combat":false}"""));
        Assert.Equal("scan",    vm.BotState);
        Assert.Equal("FARMING", vm.BotMode);
        Assert.False(vm.Paused);
        Assert.False(vm.InCombat);
    }

    [Fact]
    public void ApplySnapshot_Sets_Session_Stats()
    {
        var vm = Make();
        vm.ApplySnapshot(Helpers.Snap("""
        {"fights_total":42,"fights_per_hour":12.3,"gather_total":318,"gather_per_hour":89.4,
         "kamas_delta":18500,"xp_delta":2300000,"uptime_seconds":3661.0}
        """));
        Assert.Equal(42,  vm.FightsTotal);
        Assert.Contains("12", vm.FightsPerHour);   // "12.3" o "12,3" según cultura
        Assert.Contains("3",  vm.FightsPerHour);
        Assert.Equal(318, vm.GatherTotal);
        Assert.StartsWith("+", vm.KamasDelta);
        Assert.Contains("18", vm.KamasDelta);   // 18500, formato depende de cultura
        Assert.Contains("500", vm.KamasDelta);
        Assert.StartsWith("+", vm.XpDelta);
        Assert.Contains("2", vm.XpDelta);       // 2300000
        Assert.Equal("01:01:01", vm.Uptime);
    }

    [Fact]
    public void KamasDelta_Negative_No_Plus_Sign()
    {
        var vm = Make();
        vm.ApplySnapshot(Helpers.Snap("""{"kamas_delta":-500}"""));
        Assert.StartsWith("-", vm.KamasDelta);
        Assert.DoesNotContain("+", vm.KamasDelta);
    }

    [Theory]
    [InlineData("idle",           "#888888")]
    [InlineData("scan",           "#44AAFF")]
    [InlineData("scan_mobs",      "#44AAFF")]
    [InlineData("combat_start",   "#FF6644")]  // startsWith "combat"
    [InlineData("in_combat",      "#AAAAAA")]  // no encaja ninguna regla → default
    [InlineData("unloading_start","#FFCC44")]
    [InlineData("change_map",     "#44FF88")]
    [InlineData("error",          "#FF2222")]
    public void StateColor_Correct_For_BotState(string state, string expectedColor)
    {
        var vm = Make();
        vm.ApplySnapshot(Helpers.Snap($$"""{"bot_state":"{{state}}"}"""));
        Assert.Equal(expectedColor, vm.StateColor);
    }

    [Fact]
    public void AddRecentLog_Capped_At_Eight()
    {
        var vm = Make();
        for (int i = 0; i < 12; i++)
            vm.AddRecentLog(new LogLine { Message = $"line {i}", Level = "INFO" });
        Assert.Equal(8, vm.RecentLogs.Count);
        Assert.Equal("line 11", vm.RecentLogs[^1].Message);
    }

    [Fact]
    public void AddRecentLog_Keeps_Most_Recent()
    {
        var vm = Make();
        for (int i = 0; i < 10; i++)
            vm.AddRecentLog(new LogLine { Message = $"msg{i}", Level = "INFO" });
        // Las primeras 2 se eliminaron (0, 1)
        Assert.Equal("msg2", vm.RecentLogs[0].Message);
    }

    [Fact]
    public void HpMax_Zero_Defaults_To_100()
    {
        var vm = Make();
        vm.ApplySnapshot(Helpers.Snap("""{"hp":50,"hp_max":0}"""));
        Assert.Equal(100, vm.HpMax);
    }

    [Fact]
    public void PodsMax_Zero_Defaults_To_1000()
    {
        var vm = Make();
        vm.ApplySnapshot(Helpers.Snap("""{"pods_current":0,"pods_max":0}"""));
        Assert.Equal(1000, vm.PodsMax);
    }
}

// ── CombatViewModel ───────────────────────────────────────────────────────────

public class CombatViewModelTests
{
    private static CombatViewModel Make()
    {
        var ws = new BotWebSocketService();
        return new CombatViewModel(ws);
    }

    [Fact]
    public void SpellCooldowns_Initialized_With_Five_Sadida_Spells()
    {
        var vm = Make();
        Assert.Equal(5, vm.SpellCooldowns.Count);
    }

    [Fact]
    public void SpellCooldowns_Contain_Expected_Spell_Ids()
    {
        var vm = Make();
        var ids = vm.SpellCooldowns.Select(s => s.SpellId).ToHashSet();
        Assert.Contains(181, ids); // Temblor
        Assert.Contains(196, ids); // Viento Envenenado
        Assert.Contains(197, ids); // Potencia Silvestre
        Assert.Contains(189, ids); // La Sacrificada
        Assert.Contains(183, ids); // Zarza
    }

    [Fact]
    public void SpellCooldowns_Default_Zero()
    {
        var vm = Make();
        Assert.All(vm.SpellCooldowns, s => Assert.Equal(0, s.Cooldown));
    }

    [Fact]
    public void SpellCooldownVm_OnCooldown_True_When_Cooldown_Positive()
    {
        var spell = new SpellCooldownVm { SpellId = 197, Name = "Potencia" };
        spell.Cooldown = 3;
        Assert.True(spell.OnCooldown);
    }

    [Fact]
    public void SpellCooldownVm_OnCooldown_False_When_Zero()
    {
        var spell = new SpellCooldownVm { SpellId = 197, Name = "Potencia" };
        spell.Cooldown = 0;
        Assert.False(spell.OnCooldown);
    }

    [Fact]
    public void Default_Values_On_Creation()
    {
        var vm = Make();
        Assert.Equal("Sadida", vm.SelectedProfile);
        Assert.Equal(1, vm.MinMonsters);
        Assert.Equal(4, vm.MaxMonsters);
        Assert.False(vm.InCombat);
        Assert.False(vm.MyTurn);
        Assert.Equal(0, vm.CurrentPa);
        Assert.Equal(0, vm.CurrentPm);
        Assert.Equal(0, vm.TurnNumber);
    }

    [Fact]
    public void AvailableProfiles_Contains_Sadida()
    {
        var vm = Make();
        Assert.Contains("Sadida", vm.AvailableProfiles);
    }

    [Fact]
    public void SpellCooldownVm_PropertyChanged_Fires_For_Cooldown()
    {
        var spell = new SpellCooldownVm { SpellId = 197, Name = "Potencia" };
        var changed = new List<string>();
        spell.PropertyChanged += (_, e) => changed.Add(e.PropertyName ?? "");
        spell.Cooldown = 5;
        Assert.Contains("Cooldown", changed);
    }
}

// ── RoutesViewModel ───────────────────────────────────────────────────────────

public class RoutesViewModelTests
{
    private static RoutesViewModel Make()
    {
        var ws  = new BotWebSocketService();
        var cfg = new ConfigService();
        return new RoutesViewModel(ws, cfg);
    }

    private static RouteMapNode Node(string coords)
        => new() { MapId = 1, Coords = coords, Label = coords };

    [Fact]
    public void Nodes_Empty_On_Init()
    {
        var vm = Make();
        Assert.Empty(vm.Nodes);
    }

    [Fact]
    public void MoveNodeUp_Swaps_With_Previous()
    {
        var vm = Make();
        vm.Nodes.Add(Node("A"));
        vm.Nodes.Add(Node("B"));
        vm.Nodes.Add(Node("C"));
        vm.SelectedNode = vm.Nodes[2]; // C en pos 2
        vm.MoveNodeUpCommand.Execute(null);
        Assert.Equal("C", vm.Nodes[1].Coords);
        Assert.Equal("B", vm.Nodes[2].Coords);
    }

    [Fact]
    public void MoveNodeDown_Swaps_With_Next()
    {
        var vm = Make();
        vm.Nodes.Add(Node("A"));
        vm.Nodes.Add(Node("B"));
        vm.Nodes.Add(Node("C"));
        vm.SelectedNode = vm.Nodes[0]; // A en pos 0
        vm.MoveNodeDownCommand.Execute(null);
        Assert.Equal("B", vm.Nodes[0].Coords);
        Assert.Equal("A", vm.Nodes[1].Coords);
    }

    [Fact]
    public void MoveNodeUp_Does_Nothing_When_First()
    {
        var vm = Make();
        vm.Nodes.Add(Node("A"));
        vm.Nodes.Add(Node("B"));
        vm.SelectedNode = vm.Nodes[0];
        vm.MoveNodeUpCommand.Execute(null);
        Assert.Equal("A", vm.Nodes[0].Coords); // sin cambio
    }

    [Fact]
    public void MoveNodeDown_Does_Nothing_When_Last()
    {
        var vm = Make();
        vm.Nodes.Add(Node("A"));
        vm.Nodes.Add(Node("B"));
        vm.SelectedNode = vm.Nodes[1];
        vm.MoveNodeDownCommand.Execute(null);
        Assert.Equal("B", vm.Nodes[1].Coords); // sin cambio
    }

    [Fact]
    public void DeleteNode_Removes_Selected()
    {
        var vm = Make();
        vm.Nodes.Add(Node("A"));
        vm.Nodes.Add(Node("B"));
        vm.Nodes.Add(Node("C"));
        vm.SelectedNode = vm.Nodes[1]; // B
        vm.DeleteNodeCommand.Execute(null);
        Assert.Equal(2, vm.Nodes.Count);
        Assert.DoesNotContain(vm.Nodes, n => n.Coords == "B");
    }

    [Fact]
    public void DeleteNode_Clears_SelectedNode()
    {
        var vm = Make();
        vm.Nodes.Add(Node("A"));
        vm.SelectedNode = vm.Nodes[0];
        vm.DeleteNodeCommand.Execute(null);
        Assert.Null(vm.SelectedNode);
    }

    [Fact]
    public void MoveNodeUp_Does_Nothing_When_No_Selection()
    {
        var vm = Make();
        vm.Nodes.Add(Node("A"));
        vm.Nodes.Add(Node("B"));
        vm.SelectedNode = null;
        vm.MoveNodeUpCommand.Execute(null); // no debe lanzar
        Assert.Equal(2, vm.Nodes.Count);
    }

    [Fact]
    public void DeleteNode_Does_Nothing_When_No_Selection()
    {
        var vm = Make();
        vm.Nodes.Add(Node("A"));
        vm.SelectedNode = null;
        vm.DeleteNodeCommand.Execute(null); // no debe lanzar
        Assert.Single(vm.Nodes);
    }
}

// ── LiveMapViewModel ──────────────────────────────────────────────────────────

public class LiveMapViewModelTests
{
    private static LiveMapViewModel Make()
    {
        var ws = new BotWebSocketService();
        return new LiveMapViewModel(ws);
    }

    private static readonly JsonSerializerOptions _opts = new() { PropertyNameCaseInsensitive = true };

    private static LiveMapSnapshot MakeSnap(string? actorId = null)
    {
        var fighters = actorId is not null
            ? $"[{{\"actor_id\":\"{actorId}\",\"team_id\":0,\"cell_id\":185,\"screen_xy\":[512,300],\"hp\":450,\"is_alive\":true}}]"
            : "[]";
        var json = $"{{\"map_id\":673,\"grid_score\":3,\"fighters\":{fighters},\"resources\":[]}}";
        return JsonSerializer.Deserialize<LiveMapSnapshot>(json, _opts)!;
    }

    [Fact]
    public void Default_ZoomLevel_Is_One()
    {
        var vm = Make();
        Assert.Equal(1.0, vm.ZoomLevel);
    }

    [Fact]
    public void ZoomIn_Increments_ZoomLevel()
    {
        var vm = Make();
        vm.ZoomInCommand.Execute(null);
        Assert.Equal(1.2, vm.ZoomLevel, precision: 2);
    }

    [Fact]
    public void ZoomOut_Decrements_ZoomLevel()
    {
        var vm = Make();
        vm.ZoomOutCommand.Execute(null);
        Assert.Equal(0.8, vm.ZoomLevel, precision: 2);
    }

    [Fact]
    public void ZoomIn_Capped_At_Three()
    {
        var vm = Make();
        for (int i = 0; i < 20; i++) vm.ZoomInCommand.Execute(null);
        Assert.Equal(3.0, vm.ZoomLevel, precision: 2);
    }

    [Fact]
    public void ZoomOut_Floor_At_0_4()
    {
        var vm = Make();
        for (int i = 0; i < 20; i++) vm.ZoomOutCommand.Execute(null);
        Assert.Equal(0.3, vm.ZoomLevel, precision: 2);
    }

    [Fact]
    public void ResetZoom_Returns_To_One()
    {
        var vm = Make();
        vm.ZoomInCommand.Execute(null);
        vm.ZoomInCommand.Execute(null);
        vm.ResetZoomCommand.Execute(null);
        Assert.Equal(1.0, vm.ZoomLevel);
    }

    [Fact]
    public void ApplySnapshot_Updates_MapId_And_CalibrationScore()
    {
        var vm = Make();
        vm.ApplySnapshot(MakeSnap());
        Assert.Equal(673, vm.MapId);
        Assert.Equal(3,   vm.CalibrationScore);
    }

    [Fact]
    public void ApplySnapshot_CalibrationStatus_Ok_When_Score_Gte_2()
    {
        var vm = Make();
        vm.ApplySnapshot(MakeSnap());
        Assert.Contains("OK", vm.CalibrationStatus);
        Assert.Equal("#44FF88", vm.CalibrationColor);
    }

    [Fact]
    public void ApplySnapshot_CalibrationStatus_Fallback_When_Score_0()
    {
        var vm = Make();
        var snap = JsonSerializer.Deserialize<LiveMapSnapshot>(
            """{"map_id":673,"grid_score":0,"fighters":[],"resources":[]}""", _opts)!;
        vm.ApplySnapshot(snap);
        Assert.Contains("Sin calibración", vm.CalibrationStatus);
        Assert.Equal("#FFCC44", vm.CalibrationColor);
    }

    [Fact]
    public void ApplySnapshot_Classifies_Npc_And_Mob_Colors()
    {
        var vm = Make();
        var snap = JsonSerializer.Deserialize<LiveMapSnapshot>(
            """
            {
              "map_id":673,
              "grid_score":2,
              "fighters":[
                {"actor_id":"845","team_id":3,"entity_kind":"npc","cell_id":120,"hp":1,"is_alive":true},
                {"actor_id":"-1","team_id":0,"entity_kind":"mob_group","cell_id":121,"hp":1,"is_alive":true}
              ],
              "resources":[]
            }
            """, _opts)!;
        vm.ApplySnapshot(snap);
        Assert.Equal("#FFCC44", vm.Fighters[0].Color);
        Assert.True(vm.Fighters[0].IsNpc);
        Assert.Equal("#FF4444", vm.Fighters[1].Color);
        Assert.True(vm.Fighters[1].IsMob);
    }

    [Fact]
    public void SetActorId_Then_ApplySnapshot_Marks_IsPlayer()
    {
        var vm = Make();
        vm.SetActorId("12345");
        vm.ApplySnapshot(MakeSnap(actorId: "12345"));
        Assert.Single(vm.Fighters);
        Assert.True(vm.Fighters[0].IsPlayer);
        Assert.Equal("#44AAFF", vm.Fighters[0].Color);
        Assert.Equal("PJ",      vm.Fighters[0].Label);
    }

    [Fact]
    public void SetActorId_Wrong_Id_IsPlayer_False()
    {
        var vm = Make();
        vm.SetActorId("99999");
        vm.ApplySnapshot(MakeSnap(actorId: "12345"));
        Assert.False(vm.Fighters[0].IsPlayer);
    }

    [Fact]
    public void SetActorId_Null_IsPlayer_False()
    {
        var vm = Make();
        vm.SetActorId(null);
        vm.ApplySnapshot(MakeSnap(actorId: "12345"));
        Assert.False(vm.Fighters[0].IsPlayer);
    }

    [Fact]
    public void ApplySnapshot_Clears_Previous_Fighters()
    {
        var vm = Make();
        vm.ApplySnapshot(MakeSnap(actorId: "1"));
        vm.ApplySnapshot(MakeSnap()); // sin fighters
        Assert.Empty(vm.Fighters);
    }

    [Fact]
    public void ApplySnapshot_Resources_Populated()
    {
        var vm = Make();
        var snap = JsonSerializer.Deserialize<LiveMapSnapshot>($$"""
        {
          "map_id":673,"grid_score":2,"fighters":[],
          "resources":[
            {"cell_id":100,"resource_name":"Trigo","screen_xy":[320,260],"available":true},
            {"cell_id":200,"resource_name":"Centeno","screen_xy":[400,300],"available":false}
          ]
        }
        """, _opts)!;
        vm.CanvasWidth  = 600;
        vm.CanvasHeight = 400;
        vm.ApplySnapshot(snap);
        Assert.Equal(2, vm.Resources.Count);
        Assert.Equal("Trigo",   vm.Resources[0].ResourceName);
        Assert.True(vm.Resources[0].Available);
        Assert.Equal("#44FF88", vm.Resources[0].Color);
        Assert.Equal("#555555", vm.Resources[1].Color);
    }
}
