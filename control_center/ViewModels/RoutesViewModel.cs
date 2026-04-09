using ControlCenter.Models;
using ControlCenter.Services;
using CommunityToolkit.Mvvm.ComponentModel;
using CommunityToolkit.Mvvm.Input;
using Microsoft.Win32;
using System.Collections.ObjectModel;
using System.IO;
using System.Text.Json;

namespace ControlCenter.ViewModels;

public partial class RoutesViewModel : ObservableObject
{
    private readonly BotWebSocketService _ws;
    private readonly ConfigService _cfg;

    private static readonly JsonSerializerOptions _jsonOpts = new()
    {
        WriteIndented = true,
        PropertyNameCaseInsensitive = true,
    };

    // ── Ruta activa ───────────────────────────────────────────────────────
    [ObservableProperty] private RouteModel? _activeRoute;
    [ObservableProperty] private string _activeRoutePath = "";
    [ObservableProperty] private string _activeRouteName = "—";

    // ── Lista de nodos editables ──────────────────────────────────────────
    public ObservableCollection<RouteMapNode> Nodes { get; } = [];

    // ── Selección ─────────────────────────────────────────────────────────
    [ObservableProperty] private RouteMapNode? _selectedNode;

    public RoutesViewModel(BotWebSocketService ws, ConfigService cfg)
    {
        _ws  = ws;
        _cfg = cfg;
    }

    // ── Comandos ──────────────────────────────────────────────────────────

    [RelayCommand]
    private void LoadRoute()
    {
        var dialog = new OpenFileDialog
        {
            Title  = "Cargar ruta",
            Filter = "JSON (*.json)|*.json",
            InitialDirectory = _cfg.Settings.RoutesDir.Length > 0
                ? _cfg.Settings.RoutesDir
                : AppDomain.CurrentDomain.BaseDirectory,
        };

        if (dialog.ShowDialog() != true) return;

        try
        {
            var json = File.ReadAllText(dialog.FileName);
            var route = JsonSerializer.Deserialize<RouteModel>(json, _jsonOpts);
            if (route is null) return;

            ActiveRoute     = route;
            ActiveRoutePath = dialog.FileName;
            ActiveRouteName = route.Name;
            _cfg.Settings.RoutesDir = Path.GetDirectoryName(dialog.FileName) ?? "";
            _cfg.Save();

            Nodes.Clear();
            foreach (var node in route.Maps)
                Nodes.Add(node);
        }
        catch (Exception ex)
        {
            System.Windows.MessageBox.Show(
                $"Error al cargar ruta:\n{ex.Message}", "Error",
                System.Windows.MessageBoxButton.OK, System.Windows.MessageBoxImage.Error);
        }
    }

    [RelayCommand]
    private void SaveRoute()
    {
        if (ActiveRoute is null) return;

        // Sincronizar nodos editados de vuelta al modelo
        ActiveRoute.Maps.Clear();
        foreach (var node in Nodes)
            ActiveRoute.Maps.Add(node);

        var path = ActiveRoutePath.Length > 0 ? ActiveRoutePath : PickSavePath();
        if (path is null) return;

        var json = JsonSerializer.Serialize(ActiveRoute, _jsonOpts);
        File.WriteAllText(path, json);
        ActiveRoutePath = path;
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

    private static string? PickSavePath()
    {
        var dialog = new SaveFileDialog
        {
            Title  = "Guardar ruta",
            Filter = "JSON (*.json)|*.json",
        };
        return dialog.ShowDialog() == true ? dialog.FileName : null;
    }
}
