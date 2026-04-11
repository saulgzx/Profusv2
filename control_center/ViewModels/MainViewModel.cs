using ControlCenter.Services;
using CommunityToolkit.Mvvm.ComponentModel;
using CommunityToolkit.Mvvm.Input;
using System.Windows;

namespace ControlCenter.ViewModels;

/// <summary>
/// ViewModel del shell principal (MainWindow).
/// Gestiona la navegación entre pestañas y el estado de conexión global.
/// </summary>
public partial class MainViewModel : ObservableObject
{
    private readonly BotWebSocketService _ws;
    private readonly ConfigService _cfg;
    private readonly SettingsViewModel _settings;
    private readonly DashboardViewModel _dashboard;
    private readonly LogsViewModel _logs;
    private readonly LiveMapViewModel _liveMap;
    private readonly DatabaseViewModel _database;

    // ── Estado de conexión ─────────────────────────────────────────────────
    [ObservableProperty] private string _connectionLabel = "● Desconectado";
    [ObservableProperty] private string _connectionColor = "#FF4444";
    [ObservableProperty] private bool _isConnected;
    [ObservableProperty] private int _selectedTabIndex;

    // ── Estado del bot (resumen para la barra de título) ──────────────────
    [ObservableProperty] private string _botStatus = "IDLE";
    [ObservableProperty] private string _activeRoute = "—";
    [ObservableProperty] private string _botStateColor = "#888888";

    public MainViewModel(
        BotWebSocketService ws,
        ConfigService cfg,
        SettingsViewModel settings,
        DashboardViewModel dashboard,
        LogsViewModel logs,
        LiveMapViewModel liveMap,
        DatabaseViewModel database)
    {
        _ws = ws;
        _cfg = cfg;
        _settings = settings;
        _dashboard = dashboard;
        _logs = logs;
        _liveMap = liveMap;
        _database = database;

        _ws.ConnectionStateChanged += OnConnectionStateChanged;
        _ws.SnapshotReceived += snap =>
        {
            Application.Current.Dispatcher.Invoke(() =>
            {
                BotStatus = snap.BotState.ToUpperInvariant();
                ActiveRoute = snap.BotMode;
                _liveMap.SetActorId(snap.ActorId);
                _liveMap.SetMapId(snap.MapId);
                _dashboard.ApplySnapshot(snap);
                BotStateColor = _dashboard.StateColor;
            });
        };
        _ws.LiveMapReceived += live =>
        {
            Application.Current.Dispatcher.Invoke(() =>
            {
                _liveMap.ApplySnapshot(live);
                _database.ApplySnapshot(live);
            });
        };
        _ws.LogReceived += line =>
        {
            Application.Current.Dispatcher.Invoke(() =>
            {
                _logs.AddLine(line);
                _dashboard.AddRecentLog(line);
            });
        };

        if (_cfg.Settings.AutoConnect)
            _ = ConnectAsync();
    }

    // ── Comandos ──────────────────────────────────────────────────────────

    [RelayCommand]
    private async Task ConnectAsync()
    {
        var s = _cfg.Settings;
        await _ws.ConnectAsync(s.Host, s.Port, s.Token);
    }

    [RelayCommand]
    private async Task DisconnectAsync() => await _ws.DisconnectAsync();

    [RelayCommand]
    private async Task PauseAsync()   => await _ws.SendCommandAsync("bot.pause");

    [RelayCommand]
    private async Task ResumeAsync()  => await _ws.SendCommandAsync("bot.resume");

    [RelayCommand]
    private async Task StopAsync()    => await _ws.SendCommandAsync("bot.stop");

    // ── Handlers ──────────────────────────────────────────────────────────

    private void OnConnectionStateChanged(ConnectionState state)
    {
        Application.Current.Dispatcher.Invoke(() =>
        {
            IsConnected = state == ConnectionState.Connected;
            (ConnectionLabel, ConnectionColor) = state switch
            {
                ConnectionState.Connected    => ("● Conectado",    "#44FF88"),
                ConnectionState.Connecting   => ("◌ Conectando…",  "#FFCC44"),
                ConnectionState.Disconnected => ("● Desconectado", "#FF4444"),
                _ => ("● Desconectado", "#FF4444"),
            };
        });
    }
}
