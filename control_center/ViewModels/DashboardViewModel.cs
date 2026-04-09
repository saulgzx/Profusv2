using ControlCenter.Models;
using CommunityToolkit.Mvvm.ComponentModel;
using System.Collections.ObjectModel;

namespace ControlCenter.ViewModels;

/// <summary>
/// ViewModel del Dashboard — espeja el RuntimeSnapshot en propiedades observables.
/// ApplySnapshot() siempre se llama desde el Dispatcher.
/// </summary>
public partial class DashboardViewModel : ObservableObject
{
    // ── Personaje ─────────────────────────────────────────────────────────
    [ObservableProperty] private int _hp;
    [ObservableProperty] private int _hpMax = 100;
    [ObservableProperty] private int _pa;
    [ObservableProperty] private int _pm;
    [ObservableProperty] private int _podsCurrent;
    [ObservableProperty] private int _podsMax = 1000;
    [ObservableProperty] private double _hpPct = 100.0;
    [ObservableProperty] private double _podsPct;

    // ── Mapa ──────────────────────────────────────────────────────────────
    [ObservableProperty] private string _mapCoords = "—";
    [ObservableProperty] private int _mapId;

    // ── Estado del bot ────────────────────────────────────────────────────
    [ObservableProperty] private string _botState = "idle";
    [ObservableProperty] private string _botMode = "farming";
    [ObservableProperty] private bool _paused;
    [ObservableProperty] private bool _inCombat;

    // ── Estadísticas de sesión ────────────────────────────────────────────
    [ObservableProperty] private int _fightsTotal;
    [ObservableProperty] private string _fightsPerHour = "0.0";
    [ObservableProperty] private int _gatherTotal;
    [ObservableProperty] private string _gatherPerHour = "0.0";
    [ObservableProperty] private string _kamasDelta = "+0";
    [ObservableProperty] private string _xpDelta = "+0";
    [ObservableProperty] private string _uptime = "00:00:00";

    // ── Semáforo de estado ────────────────────────────────────────────────
    [ObservableProperty] private string _stateColor = "#888888";

    // ── Mini-log reciente (últimas 8 líneas para el Dashboard) ────────────
    public ObservableCollection<LogLine> RecentLogs { get; } = [];

    public void AddRecentLog(LogLine line)
    {
        RecentLogs.Add(line);
        while (RecentLogs.Count > 8)
            RecentLogs.RemoveAt(0);
    }

    public void ApplySnapshot(RuntimeSnapshot snap)
    {
        // Char
        Hp         = snap.Hp;
        HpMax      = snap.HpMax > 0 ? snap.HpMax : 100;
        Pa         = snap.Pa;
        Pm         = snap.Pm;
        PodsCurrent = snap.PodsCurrent;
        PodsMax    = snap.PodsMax > 0 ? snap.PodsMax : 1000;
        HpPct      = snap.HpPct;
        PodsPct    = snap.PodsPct;

        // Mapa
        MapCoords  = string.IsNullOrEmpty(snap.MapCoords) ? "—" : snap.MapCoords;
        MapId      = snap.MapId;

        // Bot
        BotState   = snap.BotState;
        BotMode    = snap.BotMode;
        Paused     = snap.Paused;
        InCombat   = snap.InCombat;

        // Stats
        FightsTotal    = snap.FightsTotal;
        FightsPerHour  = $"{snap.FightsPerHour:F1}";
        GatherTotal    = snap.GatherTotal;
        GatherPerHour  = $"{snap.GatherPerHour:F1}";
        KamasDelta     = snap.KamasDelta >= 0 ? $"+{snap.KamasDelta:N0}" : $"{snap.KamasDelta:N0}";
        XpDelta        = snap.XpDelta >= 0    ? $"+{snap.XpDelta:N0}"    : $"{snap.XpDelta:N0}";
        Uptime         = snap.Uptime.ToString(@"hh\:mm\:ss");

        // Semáforo
        StateColor = snap.BotState switch
        {
            "idle"             => "#888888",
            var s when s.StartsWith("scan")     => "#44AAFF",
            var s when s.StartsWith("combat")   => "#FF6644",
            var s when s.StartsWith("unloading")=> "#FFCC44",
            var s when s.StartsWith("nav")      => "#44FF88",
            "change_map"       => "#44FF88",
            "error"            => "#FF2222",
            _                  => "#AAAAAA",
        };
    }
}
