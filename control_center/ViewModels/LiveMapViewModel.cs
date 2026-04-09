using ControlCenter.Models;
using ControlCenter.Services;
using CommunityToolkit.Mvvm.ComponentModel;
using CommunityToolkit.Mvvm.Input;
using System.Collections.ObjectModel;
using System.Windows;

namespace ControlCenter.ViewModels;

/// <summary>
/// ViewModel del mapa live isométrico.
/// Convierte coordenadas celda→pantalla del grid Dofus a coordenadas Canvas WPF.
/// </summary>
public partial class LiveMapViewModel : ObservableObject
{
    private readonly BotWebSocketService _ws;

    // ── Colecciones de entidades en el Canvas ─────────────────────────────
    public ObservableCollection<FighterVm> Fighters { get; } = [];
    public ObservableCollection<ResourceVm> Resources { get; } = [];

    // ── Opciones de visualización ─────────────────────────────────────────
    [ObservableProperty] private bool _gridVisible = true;
    [ObservableProperty] private bool _fightersVisible = true;
    [ObservableProperty] private bool _resourcesVisible = true;
    [ObservableProperty] private double _zoomLevel = 1.0;

    // ── Info calibración ──────────────────────────────────────────────────
    [ObservableProperty] private string _calibrationStatus = "Sin datos";
    [ObservableProperty] private string _calibrationColor = "#888888";
    [ObservableProperty] private int _calibrationScore;
    [ObservableProperty] private int _mapId;
    [ObservableProperty] private string _mapLabel = "—";

    // ── Grid slopes (para recalcular si cambia zoom) ──────────────────────
    private SlopeInfo? _slopes;
    private double[]? _origin;

    // ── Canvas size (actualizado desde code-behind) ───────────────────────
    public double CanvasWidth  { get; set; } = 600;
    public double CanvasHeight { get; set; } = 400;

    public LiveMapViewModel(BotWebSocketService ws)
    {
        _ws = ws;
    }

    // ── Comandos ──────────────────────────────────────────────────────────

    [RelayCommand]
    private void ZoomIn()  => ZoomLevel = Math.Min(ZoomLevel + 0.2, 3.0);

    [RelayCommand]
    private void ZoomOut() => ZoomLevel = Math.Max(ZoomLevel - 0.2, 0.4);

    [RelayCommand]
    private void ResetZoom() => ZoomLevel = 1.0;

    [RelayCommand]
    private async Task SaveCalibrationAsync()
    {
        // Pide confirmación y envía save_calibration al bot
        if (MessageBox.Show(
            "¿Guardar el origen de calibración actual en calibration.yaml?",
            "Guardar calibración",
            MessageBoxButton.YesNo,
            MessageBoxImage.Question) == MessageBoxResult.Yes)
        {
            await _ws.SendCommandAsync("save_calibration");
        }
    }

    // ── Actualización desde snapshot ──────────────────────────────────────

    public void ApplySnapshot(LiveMapSnapshot snap)
    {
        MapId    = snap.MapId;
        MapLabel = $"Mapa {snap.MapId}";
        _slopes  = snap.Slopes;
        _origin  = snap.Origin;
        CalibrationScore = snap.GridScore;

        if (snap.GridScore >= 2)
        {
            CalibrationStatus = $"● OK (score={snap.GridScore})";
            CalibrationColor  = "#44FF88";
        }
        else
        {
            CalibrationStatus = $"⚠ Fallback (score={snap.GridScore})";
            CalibrationColor  = "#FFCC44";
        }

        // Fighters
        Fighters.Clear();
        string? myActorId = null; // TODO: recibir actor_id del snapshot principal
        foreach (var f in snap.Fighters)
        {
            var (cx, cy) = CellToCanvas(f.ScreenXy);
            Fighters.Add(new FighterVm
            {
                ActorId  = f.ActorId,
                TeamId   = f.TeamId,
                CellId   = f.CellId,
                CanvasX  = cx,
                CanvasY  = cy,
                Hp       = f.Hp,
                IsAlive  = f.IsAlive,
                IsPlayer = f.IsPlayer,
                Color    = f.IsPlayer ? "#44AAFF" : (f.TeamId == 0 ? "#FF6644" : "#888888"),
                Label    = f.IsPlayer ? "PJ" : $"T{f.TeamId}",
            });
        }

        // Resources
        Resources.Clear();
        foreach (var r in snap.Resources)
        {
            var (cx, cy) = CellToCanvas(r.ScreenXy);
            Resources.Add(new ResourceVm
            {
                CellId       = r.CellId,
                ResourceName = r.ResourceName,
                CanvasX      = cx,
                CanvasY      = cy,
                Available    = r.Available,
                Color        = r.Available ? "#44FF88" : "#555555",
            });
        }
    }

    /// <summary>
    /// Convierte la posición screen_xy del bot (píxeles absolutos de pantalla del juego)
    /// a coordenadas del Canvas WPF, aplicando el zoom.
    /// Si no hay screen_xy disponible, retorna el centro del Canvas.
    /// </summary>
    private (double x, double y) CellToCanvas(double[]? screenXy)
    {
        if (screenXy is null || screenXy.Length < 2)
            return (CanvasWidth / 2, CanvasHeight / 2);

        // screen_xy viene en píxeles de juego (1024x768 típico).
        // Normalizamos a [0,1] respecto al tamaño de juego y luego escalamos al Canvas.
        const double GameW = 1024.0;
        const double GameH = 600.0;

        double nx = screenXy[0] / GameW;
        double ny = screenXy[1] / GameH;

        return (nx * CanvasWidth * ZoomLevel, ny * CanvasHeight * ZoomLevel);
    }
}

// ── View-models de entidades del Canvas ───────────────────────────────────────

public sealed class FighterVm : ObservableObject
{
    public string ActorId  { get; init; } = "";
    public int    TeamId   { get; init; }
    public int    CellId   { get; init; }
    public double CanvasX  { get; init; }
    public double CanvasY  { get; init; }
    public int    Hp       { get; init; }
    public bool   IsAlive  { get; init; }
    public bool   IsPlayer { get; init; }
    public string Color    { get; init; } = "#888888";
    public string Label    { get; init; } = "";

    // Posición del centro del dot (14x14 → offset -7)
    public double DotLeft => CanvasX - 7;
    public double DotTop  => CanvasY - 7;
}

public sealed class ResourceVm : ObservableObject
{
    public int    CellId       { get; init; }
    public string ResourceName { get; init; } = "";
    public double CanvasX      { get; init; }
    public double CanvasY      { get; init; }
    public bool   Available    { get; init; }
    public string Color        { get; init; } = "#44FF88";

    public double DotLeft => CanvasX - 5;
    public double DotTop  => CanvasY - 5;
}
