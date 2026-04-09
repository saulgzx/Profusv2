using ControlCenter.Services;
using CommunityToolkit.Mvvm.ComponentModel;
using CommunityToolkit.Mvvm.Input;

namespace ControlCenter.ViewModels;

/// <summary>
/// ViewModel de la pestaña Settings — gestiona la conexión WS y parámetros del bot.
/// </summary>
public partial class SettingsViewModel : ObservableObject
{
    private readonly BotWebSocketService _ws;
    private readonly ConfigService _cfg;

    // ── Conexión WS ───────────────────────────────────────────────────────
    [ObservableProperty] private string _host = "localhost";
    [ObservableProperty] private int _port = 8765;
    [ObservableProperty] private string _token = "";
    [ObservableProperty] private bool _autoConnect = true;

    // ── Estado visual de conexión ─────────────────────────────────────────
    [ObservableProperty] private string _connectionStatus = "● Desconectado";
    [ObservableProperty] private string _connectionColor = "#FF4444";
    [ObservableProperty] private bool _isConnected;

    // ── Parámetros del bot (se envían vía IPC) ────────────────────────────
    [ObservableProperty] private double _podsTriggerPct   = 88.0;
    [ObservableProperty] private double _hpFleePct        = 18.0;
    [ObservableProperty] private int    _combatTimeoutS   = 42;
    [ObservableProperty] private int    _navTimeoutS      = 28;
    [ObservableProperty] private string _windowTitle      = "Dofus";
    [ObservableProperty] private int    _monitorIndex     = 1;

    // ── Preferencias de UI ────────────────────────────────────────────────
    [ObservableProperty] private int _logMaxLines = 1000;

    public SettingsViewModel(BotWebSocketService ws, ConfigService cfg)
    {
        _ws  = ws;
        _cfg = cfg;

        // Cargar valores guardados
        var s = cfg.Settings;
        Host        = s.Host;
        Port        = s.Port;
        Token       = s.Token;
        AutoConnect = s.AutoConnect;
        LogMaxLines = s.LogMaxLines;

        _ws.ConnectionStateChanged += state =>
        {
            System.Windows.Application.Current.Dispatcher.Invoke(() =>
            {
                IsConnected = state == ConnectionState.Connected;
                (ConnectionStatus, ConnectionColor) = state switch
                {
                    ConnectionState.Connected    => ("● Conectado",    "#44FF88"),
                    ConnectionState.Connecting   => ("◌ Conectando…",  "#FFCC44"),
                    ConnectionState.Disconnected => ("● Desconectado", "#FF4444"),
                    _ => ("● Desconectado", "#FF4444"),
                };
            });
        };
    }

    // ── Comandos ──────────────────────────────────────────────────────────

    [RelayCommand]
    private async Task ConnectAsync()
    {
        SaveConnectionSettings();
        await _ws.ConnectAsync(Host, Port, Token);
    }

    [RelayCommand]
    private async Task DisconnectAsync() => await _ws.DisconnectAsync();

    [RelayCommand]
    private async Task SaveBotConfigAsync()
    {
        await _ws.SendCommandAsync("set_config", new Dictionary<string, object>
        {
            ["pods_trigger_pct"] = PodsTriggerPct,
            ["hp_flee_pct"]      = HpFleePct,
            ["combat_timeout_s"] = CombatTimeoutS,
            ["nav_timeout_s"]    = NavTimeoutS,
        });
        SaveConnectionSettings();
    }

    private void SaveConnectionSettings()
    {
        _cfg.Settings.Host        = Host;
        _cfg.Settings.Port        = Port;
        _cfg.Settings.Token       = Token;
        _cfg.Settings.AutoConnect = AutoConnect;
        _cfg.Settings.LogMaxLines = LogMaxLines;
        _cfg.Save();
    }
}
