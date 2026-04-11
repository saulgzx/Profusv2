using ControlCenter.Models;
using ControlCenter.Services;
using CommunityToolkit.Mvvm.ComponentModel;
using CommunityToolkit.Mvvm.Input;
using System.Collections.ObjectModel;
using System.Linq;
using System.Runtime.InteropServices;
using System.Windows;

namespace ControlCenter.ViewModels;

public partial class LiveMapViewModel : ObservableObject
{
    private readonly BotWebSocketService _ws;
    private string? _actorId;
    private readonly HashSet<int> _calibrationSampleCells = [];
    private double[]? _lastOrigin;
    private SlopeInfo? _lastSlopes;

    public event Action? RedrawRequested;

    public ObservableCollection<FighterVm> Fighters { get; } = [];
    public ObservableCollection<ResourceVm> Resources { get; } = [];
    public ObservableCollection<MapEntityVm> MapEntities { get; } = [];

    [ObservableProperty] private bool _gridVisible = true;
    [ObservableProperty] private bool _fightersVisible = true;
    [ObservableProperty] private bool _resourcesVisible = true;
    [ObservableProperty] private double _zoomLevel = 1.0;

    [ObservableProperty] private string _calibrationStatus = "Sin datos";
    [ObservableProperty] private string _calibrationColor = "#888888";
    [ObservableProperty] private int _calibrationScore;
    [ObservableProperty] private int _mapId;
    [ObservableProperty] private string _mapLabel = "—";
    [ObservableProperty] private string _calibrationDetail = "";
    [ObservableProperty] private int? _selectedCellId;
    [ObservableProperty] private string _selectedCellLabel = "Sin celda seleccionada";
    [ObservableProperty] private MapEntityVm? _selectedMapEntity;
    [ObservableProperty] private bool _isCapturingCalibration;

    public int CellCount { get; private set; } = 560;
    public double CanvasWidth { get; set; } = 800;
    public double CanvasHeight { get; set; } = 600;

    public LiveMapViewModel(BotWebSocketService ws)
    {
        _ws = ws;
    }

    [RelayCommand]
    private void ZoomIn() => ZoomLevel = Math.Min(ZoomLevel + 0.2, 3.0);

    [RelayCommand]
    private void ZoomOut() => ZoomLevel = Math.Max(ZoomLevel - 0.2, 0.3);

    [RelayCommand]
    private void ResetZoom() => ZoomLevel = 1.0;

    [RelayCommand]
    private async Task SaveCalibrationAsync()
    {
        if (MessageBox.Show(
            "¿Guardar calibración actual en calibration.yaml?",
            "Guardar calibración",
            MessageBoxButton.YesNo,
            MessageBoxImage.Question) == MessageBoxResult.Yes)
        {
            await _ws.SendCommandAsync("save_calibration");
        }
    }

    [RelayCommand]
    private async Task CaptureCalibrationSampleAsync()
    {
        if (MapId <= 0)
        {
            MessageBox.Show("No hay map_id activo para calibrar.", "Calibración", MessageBoxButton.OK, MessageBoxImage.Information);
            return;
        }
        if (SelectedCellId is null || SelectedCellId < 0)
        {
            MessageBox.Show("Selecciona una celda en el LiveMap o una entidad en la tabla GM.", "Calibración", MessageBoxButton.OK, MessageBoxImage.Information);
            return;
        }

        try
        {
            IsCapturingCalibration = true;
            CalibrationDetail = $"Pon el mouse sobre la celda real {SelectedCellId} en el juego. Capturo en 3s...";
            await Task.Delay(3000);
            var cursor = GetCursorPosition();
            await _ws.SendCommandAsync("grid.capture_sample", new Dictionary<string, object>
            {
                ["map_id"] = MapId,
                ["cell_id"] = SelectedCellId.Value,
                ["screen_x"] = cursor.X,
                ["screen_y"] = cursor.Y,
                ["actor_id"] = SelectedMapEntity?.ActorId ?? "",
                ["entity_kind"] = SelectedMapEntity?.EntityKind ?? "",
            });
            CalibrationDetail = $"Muestra enviada: map_id={MapId} cell={SelectedCellId} mouse=({cursor.X},{cursor.Y})";
        }
        finally
        {
            IsCapturingCalibration = false;
        }
    }

    [RelayCommand]
    private void MoveMouseToSelected()
    {
        if (SelectedMapEntity is null)
        {
            MessageBox.Show("Selecciona una entidad en la tabla GM primero.", "Sin selección",
                MessageBoxButton.OK, MessageBoxImage.Information);
            return;
        }

        // Intentar usar coordenadas de pantalla ya calculadas en FighterVm
        var fighter = Fighters.FirstOrDefault(f => f.ActorId == SelectedMapEntity.ActorId
                                                 || f.CellId == SelectedMapEntity.CellId);
        if (fighter is not null && fighter.ScreenX != int.MinValue)
        {
            SetCursorPos(fighter.ScreenX, fighter.ScreenY);
            CalibrationDetail = $"Mouse → actor={SelectedMapEntity.ActorId} celda={SelectedMapEntity.CellId} pantalla=({fighter.ScreenX},{fighter.ScreenY})";
            return;
        }

        // Fallback: calcular desde grid_xy + origin + slopes
        if (_lastOrigin is null || _lastSlopes is null
            || SelectedMapEntity.GridXyCol == int.MinValue)
        {
            MessageBox.Show("Sin datos de calibración para calcular posición en pantalla.", "Sin origen",
                MessageBoxButton.OK, MessageBoxImage.Warning);
            return;
        }

        var col = SelectedMapEntity.GridXyCol;
        var row = SelectedMapEntity.GridXyRow;
        var screenX = (int)(_lastOrigin[0] + col * _lastSlopes.ColX + row * _lastSlopes.RowX);
        var screenY = (int)(_lastOrigin[1] + col * _lastSlopes.ColY + row * _lastSlopes.RowY);
        SetCursorPos(screenX, screenY);
        CalibrationDetail = $"Mouse → actor={SelectedMapEntity.ActorId} celda={SelectedMapEntity.CellId} pantalla=({screenX},{screenY})";
    }

    [RelayCommand]
    private async Task ApplyAsDefaultOriginAsync()
    {
        if (MapId <= 0)
        {
            MessageBox.Show("No hay mapa activo.", "Sin mapa", MessageBoxButton.OK, MessageBoxImage.Information);
            return;
        }
        if (MessageBox.Show(
            $"¿Usar la calibración del mapa {MapId} como origen predeterminado para todos los mapas?",
            "Aplicar como predeterminado",
            MessageBoxButton.YesNo,
            MessageBoxImage.Question) != MessageBoxResult.Yes)
            return;

        await _ws.SendCommandAsync("grid.set_default_origin");
    }

    [RelayCommand]
    private async Task ClearCalibrationSamplesAsync()
    {
        if (MapId <= 0)
            return;

        if (MessageBox.Show(
            $"¿Eliminar todas las muestras manuales del mapa {MapId}?",
            "Limpiar calibración",
            MessageBoxButton.YesNo,
            MessageBoxImage.Warning) != MessageBoxResult.Yes)
            return;

        await _ws.SendCommandAsync("grid.clear_samples", new Dictionary<string, object>
        {
            ["map_id"] = MapId,
        });
        CalibrationDetail = $"Se solicitó limpiar las muestras del mapa {MapId}.";
    }

    public void SetActorId(string? actorId) => _actorId = actorId;

    public void SetMapId(int mapId) { if (mapId > 0) MapId = mapId; }

    public bool HasCalibrationSample(int cellId) => _calibrationSampleCells.Contains(cellId);

    public void SetSelectedCell(int? cellId)
    {
        SelectedCellId = cellId;
        SelectedCellLabel = cellId is int value && value >= 0
            ? $"Celda seleccionada: {value}"
            : "Sin celda seleccionada";
        if (cellId is int selected && SelectedMapEntity?.CellId != selected)
            SelectedMapEntity = MapEntities.FirstOrDefault(item => item.CellId == selected);
        RedrawRequested?.Invoke();
    }

    public void ApplySnapshot(LiveMapSnapshot snap)
    {
        if (snap.MapId > 0) MapId = snap.MapId;
        CellCount = snap.CellCount > 0 ? snap.CellCount : 560;
        MapLabel = MapId > 0 ? $"Mapa {MapId}" : "—";
        if (snap.Origin is { Length: >= 2 }) _lastOrigin = snap.Origin;
        if (snap.Slopes is not null) _lastSlopes = snap.Slopes;
        CalibrationScore = snap.GridScore;

        _calibrationSampleCells.Clear();
        foreach (var cellId in snap.CalibrationSampleCells)
            _calibrationSampleCells.Add(cellId);

        if (!string.IsNullOrWhiteSpace(snap.CalibrationMethod))
        {
            CalibrationStatus = $"● {snap.CalibrationMethod.ToUpperInvariant()}";
            CalibrationColor = snap.CalibrationRmsError <= 4.0 ? "#44FF88" : "#FFCC44";
            CalibrationDetail = $"muestras={snap.CalibrationSampleCount} | rms={snap.CalibrationRmsError:0.0}px | max={snap.CalibrationMaxError:0.0}px";
        }
        else
        {
            CalibrationStatus = snap.GridScore >= 2
                ? $"● OK (score={snap.GridScore})"
                : "⚠ Sin calibración";
            CalibrationColor = snap.GridScore >= 2 ? "#44FF88" : "#FFCC44";
            if (!IsCapturingCalibration)
            {
                CalibrationDetail = snap.CalibrationSampleCount > 0
                    ? $"muestras={snap.CalibrationSampleCount}"
                    : "Captura varias celdas del mapa para calibración precisa.";
            }
        }

        Fighters.Clear();
        var fighterActorIds = new HashSet<string>(StringComparer.Ordinal);
        foreach (var fighter in snap.Fighters)
        {
            bool isPlayer = !string.IsNullOrEmpty(_actorId) && fighter.ActorId == _actorId;
            var entityKind = isPlayer ? "player" : NormalizeEntityKind(fighter.EntityKind, fighter.TeamId);
            var isCombatEnemy = entityKind == "fighter" && fighter.TeamId == 0;
            var color = entityKind switch
            {
                "npc" => "#FFCC44",
                "mob_group" => "#FF4444",
                "fighter" when fighter.TeamId == 0 => "#FF4444",
                _ => "#44AAFF",
            };
            var label = entityKind switch
            {
                "npc" => "NPC",
                "mob_group" => "Mob",
                "fighter" => $"T{fighter.TeamId}",
                _ => isPlayer ? "PJ" : "Plr",
            };
            Fighters.Add(new FighterVm
            {
                ActorId = fighter.ActorId,
                TeamId = fighter.TeamId,
                EntityKind = entityKind,
                CellId = fighter.CellId,
                Hp = fighter.Hp,
                IsAlive = fighter.IsAlive,
                IsPlayer = isPlayer,
                IsNpc = entityKind == "npc",
                IsMob = entityKind == "mob_group" || isCombatEnemy,
                Color = color,
                Label = label,
                ScreenX = fighter.ScreenXy is { Length: >= 2 } ? (int)fighter.ScreenXy[0] : int.MinValue,
                ScreenY = fighter.ScreenXy is { Length: >= 2 } ? (int)fighter.ScreenXy[1] : int.MinValue,
            });
            fighterActorIds.Add(fighter.ActorId);
        }

        foreach (var actor in snap.MapActors)
        {
            if (fighterActorIds.Contains(actor.ActorId))
                continue;

            var entityKind = ClassifyMapActor(actor);
            if (entityKind is not ("player" or "npc"))
                continue;

            bool isPlayer = !string.IsNullOrEmpty(_actorId) && actor.ActorId == _actorId;
            Fighters.Add(new FighterVm
            {
                ActorId = actor.ActorId,
                TeamId = entityKind == "npc" ? 3 : 2,
                EntityKind = isPlayer ? "player" : entityKind,
                CellId = actor.CellId,
                Hp = 100,
                IsAlive = true,
                IsPlayer = isPlayer,
                IsNpc = !isPlayer && entityKind == "npc",
                IsMob = false,
                Color = isPlayer ? "#44AAFF" : (entityKind == "npc" ? "#FFCC44" : "#44AAFF"),
                Label = isPlayer ? "PJ" : (entityKind == "npc" ? "NPC" : "Plr"),
            });
            fighterActorIds.Add(actor.ActorId);
        }

        Resources.Clear();
        foreach (var resource in snap.Resources)
        {
            Resources.Add(new ResourceVm
            {
                CellId = resource.CellId,
                ResourceName = resource.ResourceName,
                Available = resource.Available,
                Color = resource.Available ? "#44FF88" : "#555555",
            });
        }

        MapEntities.Clear();
        foreach (var actor in snap.MapActors)
        {
            var entityKind = ClassifyMapActor(actor);
            var gridXy = actor.GridXy is { Count: >= 2 } ? $"({actor.GridXy[0]}, {actor.GridXy[1]})" : "—";
            var templateStr = actor.TemplateIds.Count > 0 ? string.Join(",", actor.TemplateIds) : "";
            var levelsStr = actor.Levels.Count > 0 ? string.Join(",", actor.Levels) : "";
            MapEntities.Add(new MapEntityVm
            {
                Operation = actor.Operation,
                ActorId = actor.ActorId,
                CellId = actor.CellId,
                GridXy = gridXy,
                GridXyCol = actor.GridXy is { Count: >= 2 } ? actor.GridXy[0] : int.MinValue,
                GridXyRow = actor.GridXy is { Count: >= 2 } ? actor.GridXy[1] : int.MinValue,
                EntityKind = entityKind,
                TemplateIds = templateStr,
                TotalMonsters = actor.TotalMonsters,
                TotalLevel = actor.TotalLevel,
                Levels = levelsStr,
                Direction = actor.Direction,
                Extras = actor.Extras,
                Raw = actor.Raw,
            });
        }

        if (SelectedCellId is int selectedCell && SelectedMapEntity?.CellId != selectedCell)
            SelectedMapEntity = MapEntities.FirstOrDefault(item => item.CellId == selectedCell);

        RedrawRequested?.Invoke();
    }

    partial void OnSelectedMapEntityChanged(MapEntityVm? value)
    {
        if (value is null)
            return;
        SelectedCellId = value.CellId;
        SelectedCellLabel = $"Celda seleccionada: {value.CellId} | actor={value.ActorId}";
        RedrawRequested?.Invoke();
    }

    private static string NormalizeEntityKind(string? entityKind, int teamId)
    {
        var kind = (entityKind ?? "").Trim().ToLowerInvariant();
        if (!string.IsNullOrWhiteSpace(kind))
            return kind;
        return teamId switch
        {
            0 => "mob_group",
            3 => "npc",
            _ => "player",
        };
    }

    private static string ClassifyMapActor(MapActorInfo actor)
    {
        var kind = (actor.EntityKind ?? "").Trim().ToLowerInvariant();
        if (kind is "player" or "npc" or "mob_group" or "fight_marker" or "removed")
            return kind;

        if (int.TryParse(actor.ActorId, out var actorId))
        {
            if (actorId < 0)
                return "mob_group";
            if (actorId > 0 && actorId < 10000)
                return "npc";
            if (actorId >= 10000)
                return LooksLikePlayerName(actor.Extras) ? "player" : "other";
        }

        return LooksLikePlayerName(actor.Extras) ? "player" : "other";
    }

    private static bool LooksLikePlayerName(string extras)
    {
        if (string.IsNullOrWhiteSpace(extras))
            return false;
        var firstPart = extras.Split(';')[0].Trim();
        if (string.IsNullOrWhiteSpace(firstPart))
            return false;
        if (int.TryParse(firstPart, out _))
            return false;

        var commaParts = firstPart.Split(',', StringSplitOptions.RemoveEmptyEntries | StringSplitOptions.TrimEntries);
        if (commaParts.Length > 0 && commaParts.All(part => int.TryParse(part, out _)))
            return false;

        return firstPart.Any(char.IsLetter);
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct NativePoint
    {
        public int X;
        public int Y;
    }

    [DllImport("user32.dll")]
    private static extern bool GetCursorPos(out NativePoint lpPoint);

    [DllImport("user32.dll")]
    private static extern bool SetCursorPos(int x, int y);

    private static NativePoint GetCursorPosition()
    {
        _ = GetCursorPos(out var point);
        return point;
    }
}

public sealed class FighterVm
{
    public string ActorId { get; init; } = "";
    public int TeamId { get; init; }
    public string EntityKind { get; init; } = "";
    public int CellId { get; init; }
    public int Hp { get; init; }
    public bool IsAlive { get; init; } = true;
    public bool IsPlayer { get; init; }
    public bool IsNpc { get; init; }
    public bool IsMob { get; init; }
    public string Color { get; init; } = "#888888";
    public string Label { get; init; } = "";
    public int ScreenX { get; init; } = int.MinValue;
    public int ScreenY { get; init; } = int.MinValue;
}

public sealed class ResourceVm
{
    public int CellId { get; init; }
    public string ResourceName { get; init; } = "";
    public bool Available { get; init; }
    public string Color { get; init; } = "#44FF88";
}

public sealed class MapEntityVm
{
    public string Operation { get; init; } = "+";
    public string ActorId { get; init; } = "";
    public int CellId { get; init; }
    public string GridXy { get; init; } = "";
    public int GridXyCol { get; init; } = int.MinValue;
    public int GridXyRow { get; init; } = int.MinValue;
    public string EntityKind { get; init; } = "";
    public string TemplateIds { get; init; } = "";
    public int TotalMonsters { get; init; }
    public int TotalLevel { get; init; }
    public string Levels { get; init; } = "";
    public int Direction { get; init; }
    public string Extras { get; init; } = "";
    public string Raw { get; init; } = "";
}
