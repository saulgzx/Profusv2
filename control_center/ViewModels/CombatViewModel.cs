using ControlCenter.Models;
using ControlCenter.Services;
using CommunityToolkit.Mvvm.ComponentModel;
using CommunityToolkit.Mvvm.Input;
using System.Collections.ObjectModel;
using System.Windows;

namespace ControlCenter.ViewModels;

/// <summary>
/// ViewModel de configuración de combate: perfil activo, filtro de mobs, opciones.
/// Los cambios se envían al bot vía WS command "set_combat_config".
/// </summary>
public partial class CombatViewModel : ObservableObject
{
    private readonly BotWebSocketService _ws;

    // ── Perfil ────────────────────────────────────────────────────────────
    public string[] AvailableProfiles { get; } = ["Sadida"];

    [ObservableProperty] private string _selectedProfile = "Sadida";

    // ── Filtro de mobs ────────────────────────────────────────────────────
    [ObservableProperty] private int _minMonsters = 1;
    [ObservableProperty] private int _maxMonsters = 4;
    [ObservableProperty] private string _blacklistInput = "";

    // ── Opciones de combate ───────────────────────────────────────────────
    [ObservableProperty] private double _hpFleeThreshold = 18.0;
    [ObservableProperty] private int _combatTimeoutS = 42;

    // ── Información del turno actual (live) ───────────────────────────────
    [ObservableProperty] private bool _inCombat;
    [ObservableProperty] private bool _myTurn;
    [ObservableProperty] private int _currentPa;
    [ObservableProperty] private int _currentPm;
    [ObservableProperty] private int _turnNumber;

    // ── Cooldowns de hechizos (Sadida) ────────────────────────────────────
    public ObservableCollection<SpellCooldownVm> SpellCooldowns { get; } = [];

    public CombatViewModel(BotWebSocketService ws)
    {
        _ws = ws;

        // Hechizos del perfil Sadida
        SpellCooldowns.Add(new SpellCooldownVm { SpellId = 181, Name = "Temblor",    Key = "1", PaCost = 3 });
        SpellCooldowns.Add(new SpellCooldownVm { SpellId = 196, Name = "Viento",     Key = "2", PaCost = 2 });
        SpellCooldowns.Add(new SpellCooldownVm { SpellId = 197, Name = "Potencia",   Key = "3", PaCost = 3 });
        SpellCooldowns.Add(new SpellCooldownVm { SpellId = 189, Name = "Sacrificada",Key = "4", PaCost = 2 });
        SpellCooldowns.Add(new SpellCooldownVm { SpellId = 183, Name = "Zarza",      Key = "5", PaCost = 3 });

        // Suscribir a snapshots para actualizar estado de combate en tiempo real
        _ws.SnapshotReceived += OnSnapshotReceived;
    }

    private void OnSnapshotReceived(RuntimeSnapshot snap)
    {
        Application.Current.Dispatcher.Invoke(() =>
        {
            InCombat    = snap.InCombat;
            MyTurn      = snap.MyTurn;
            CurrentPa   = snap.Pa;
            CurrentPm   = snap.Pm;
            TurnNumber  = snap.TurnNumber;

            // Actualizar cooldowns de hechizos
            if (snap.SpellCooldowns is not null)
            {
                foreach (var spell in SpellCooldowns)
                {
                    spell.Cooldown = snap.SpellCooldowns.TryGetValue(spell.SpellId.ToString(), out var cd) ? cd : 0;
                }
            }
        });
    }

    // ── Comandos ──────────────────────────────────────────────────────────

    [RelayCommand]
    private async Task ApplyCombatConfigAsync()
    {
        var blacklist = _blacklistInput
            .Split(',', StringSplitOptions.RemoveEmptyEntries | StringSplitOptions.TrimEntries)
            .Select(s => int.TryParse(s, out var id) ? id : -1)
            .Where(id => id >= 0)
            .ToList();

        await _ws.SendCommandAsync("set_combat_config", new Dictionary<string, object>
        {
            ["profile"]        = SelectedProfile,
            ["min_monsters"]   = MinMonsters,
            ["max_monsters"]   = MaxMonsters,
            ["blacklist"]      = blacklist,
            ["hp_flee_pct"]    = HpFleeThreshold,
            ["combat_timeout"] = CombatTimeoutS,
        });
    }

    [RelayCommand]
    private async Task ForceEndTurnAsync()
        => await _ws.SendCommandAsync("force_end_turn");
}

public sealed class SpellCooldownVm : ObservableObject
{
    public int    SpellId  { get; init; }
    public string Name     { get; init; } = "";
    public string Key      { get; init; } = "";
    public int    PaCost   { get; init; }

    private int _cooldown;
    public int Cooldown
    {
        get => _cooldown;
        set => SetProperty(ref _cooldown, value);
    }

    public bool OnCooldown => Cooldown > 0;
}
