using ControlCenter.Models;
using ControlCenter.Services;
using CommunityToolkit.Mvvm.ComponentModel;
using CommunityToolkit.Mvvm.Input;
using System.Collections.ObjectModel;
using System.IO;
using System.Text.Json;

namespace ControlCenter.ViewModels;

// ── Wrapper de nodo con columna de salidas calculada ─────────────────────────
public sealed class RouteNodeVm
{
    public RouteMapNode Source { get; }

    public int    MapId  => Source.MapId;
    public string Coords { get => Source.Coords; set => Source.Coords = value; }
    public string Label  { get => Source.Label;  set => Source.Label  = value; }

    public string Directions => string.Join("  ", Source.Move.Select(kv =>
        $"{Arrow(kv.Key)} {kv.Key}→{kv.Value.MapId}"));

    public RouteNodeVm(RouteMapNode src) => Source = src;

    private static string Arrow(string dir) => dir switch
    {
        "up"    => "↑",
        "down"  => "↓",
        "left"  => "←",
        "right" => "→",
        _       => "·",
    };
}

// ── Entrada de la lista de rutas disponibles ──────────────────────────────────
public sealed record RouteFileEntry(string Name, string FullPath);

// ── ViewModel principal ───────────────────────────────────────────────────────
public partial class RoutesViewModel : ObservableObject
{
    private readonly BotWebSocketService _ws;
    private readonly ConfigService _cfg;

    private static readonly JsonSerializerOptions _jsonOpts = new()
    {
        WriteIndented = true,
        PropertyNameCaseInsensitive = true,
    };

    // ── Archivos disponibles ──────────────────────────────────────────────
    public ObservableCollection<RouteFileEntry> AvailableRoutes { get; } = [];

    [ObservableProperty] private RouteFileEntry? _selectedRouteFile;

    partial void OnSelectedRouteFileChanged(RouteFileEntry? value)
    {
        if (value is not null) LoadRouteFromFile(value.FullPath);
    }

    // ── Ruta activa ───────────────────────────────────────────────────────
    [ObservableProperty] private RouteModel? _activeRoute;
    [ObservableProperty] private string _activeRoutePath = "";
    [ObservableProperty] private string _activeRouteName = "—";

    // ── Lista de nodos (wrappers) ─────────────────────────────────────────
    public ObservableCollection<RouteNodeVm> Nodes { get; } = [];

    [ObservableProperty] private RouteNodeVm? _selectedNode;

    // ── Carpeta de rutas detectada ────────────────────────────────────────
    private string _routesDir = "";

    public RoutesViewModel(BotWebSocketService ws, ConfigService cfg)
    {
        _ws  = ws;
        _cfg = cfg;
        DetectAndLoadRoutes();
    }

    // ── Comandos ──────────────────────────────────────────────────────────

    [RelayCommand]
    private void RefreshRouteList() => DetectAndLoadRoutes();

    [RelayCommand]
    private void SaveRoute()
    {
        if (ActiveRoute is null) return;

        // Sincronizar nodos editados de vuelta al modelo
        ActiveRoute.Maps.Clear();
        foreach (var n in Nodes)
            ActiveRoute.Maps.Add(n.Source);

        var path = ActiveRoutePath.Length > 0 ? ActiveRoutePath : PickSavePath();
        if (path is null) return;

        var json = JsonSerializer.Serialize(ActiveRoute, _jsonOpts);
        File.WriteAllText(path, json);
        ActiveRoutePath = path;

        // Re-escanear para actualizar la lista si se guardó en routes/
        DetectAndLoadRoutes();
    }

    [RelayCommand]
    private async Task ActivateRouteAsync()
    {
        if (ActiveRoute is null) return;
        await _ws.SendCommandAsync("set_route", new Dictionary<string, object>
        {
            ["route_name"] = ActiveRoute.Name,
        });
    }

    [RelayCommand]
    private void MoveNodeUp()
    {
        if (SelectedNode is null) return;
        var idx = Nodes.IndexOf(SelectedNode);
        if (idx <= 0) return;
        Nodes.Move(idx, idx - 1);
    }

    [RelayCommand]
    private void MoveNodeDown()
    {
        if (SelectedNode is null) return;
        var idx = Nodes.IndexOf(SelectedNode);
        if (idx < 0 || idx >= Nodes.Count - 1) return;
        Nodes.Move(idx, idx + 1);
    }

    [RelayCommand]
    private void DeleteNode()
    {
        if (SelectedNode is null) return;
        Nodes.Remove(SelectedNode);
        SelectedNode = null;
    }

    // ── Helpers ───────────────────────────────────────────────────────────

    private void DetectAndLoadRoutes()
    {
        var dir = FindRoutesDir();
        _routesDir = dir ?? "";

        AvailableRoutes.Clear();
        if (dir is null) return;

        foreach (var f in Directory.GetFiles(dir, "*.json").OrderBy(f => f))
        {
            var name = Path.GetFileNameWithoutExtension(f);
            AvailableRoutes.Add(new RouteFileEntry(name, f));
        }

        // Re-seleccionar la ruta activa si sigue disponible
        if (ActiveRoutePath.Length > 0)
        {
            var match = AvailableRoutes.FirstOrDefault(r => r.FullPath == ActiveRoutePath);
            if (match is not null)
                SelectedRouteFile = match;
        }
    }

    private static string? FindRoutesDir()
    {
        var dir = AppContext.BaseDirectory;
        for (int i = 0; i < 6; i++)
        {
            var candidate = Path.Combine(dir, "routes");
            if (Directory.Exists(candidate))
                return candidate;
            var parent = Directory.GetParent(dir);
            if (parent == null) break;
            dir = parent.FullName;
        }
        return null;
    }

    private void LoadRouteFromFile(string path)
    {
        try
        {
            var json  = File.ReadAllText(path);
            var route = JsonSerializer.Deserialize<RouteModel>(json, _jsonOpts);
            if (route is null) return;

            ActiveRoute     = route;
            ActiveRoutePath = path;
            ActiveRouteName = route.Name;

            Nodes.Clear();
            foreach (var node in route.Maps)
                Nodes.Add(new RouteNodeVm(node));
        }
        catch (Exception ex)
        {
            System.Windows.MessageBox.Show(
                $"Error al cargar ruta:\n{ex.Message}", "Error",
                System.Windows.MessageBoxButton.OK, System.Windows.MessageBoxImage.Error);
        }
    }

    private static string? PickSavePath()
    {
        var dialog = new Microsoft.Win32.SaveFileDialog
        {
            Title  = "Guardar ruta",
            Filter = "JSON (*.json)|*.json",
        };
        return dialog.ShowDialog() == true ? dialog.FileName : null;
    }
}
