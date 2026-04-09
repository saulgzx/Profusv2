using ControlCenter.Models;
using System.Net.WebSockets;
using System.Text;
using System.Text.Json;

namespace ControlCenter.Services;

/// <summary>
/// Servicio que gestiona la conexión WebSocket con el bot Python.
/// Thread-safe: produce eventos en el thread WS, los suscriptores
/// los reciben en ese mismo thread (dispatch a UI es responsabilidad del ViewModel).
/// </summary>
public sealed class BotWebSocketService : IDisposable
{
    // ── Eventos públicos ──────────────────────────────────────────────────
    public event Action<RuntimeSnapshot>? SnapshotReceived;
    public event Action<LiveMapSnapshot>? LiveMapReceived;
    public event Action<LogLine>? LogReceived;
    public event Action<ConnectionState>? ConnectionStateChanged;

    // ── Estado ────────────────────────────────────────────────────────────
    public ConnectionState State { get; private set; } = ConnectionState.Disconnected;
    public string LastError { get; private set; } = "";

    private ClientWebSocket? _ws;
    private CancellationTokenSource _cts = new();
    private readonly SemaphoreSlim _sendLock = new(1, 1);

    private static readonly JsonSerializerOptions _jsonOpts = new()
    {
        PropertyNameCaseInsensitive = true,
    };

    // ── Conexión ──────────────────────────────────────────────────────────

    public async Task ConnectAsync(string host, int port, string token, CancellationToken ct = default)
    {
        if (State == ConnectionState.Connected || State == ConnectionState.Connecting)
            return;

        SetState(ConnectionState.Connecting);
        LastError = "";

        try
        {
            _cts.Cancel();
            _cts.Dispose();
            _cts = new CancellationTokenSource();

            _ws?.Dispose();
            _ws = new ClientWebSocket();

            if (!string.IsNullOrEmpty(token))
                _ws.Options.SetRequestHeader("Authorization", $"Bearer {token}");

            var uri = new Uri($"ws://{host}:{port}");
            using var linked = CancellationTokenSource.CreateLinkedTokenSource(ct, _cts.Token);
            await _ws.ConnectAsync(uri, linked.Token);

            SetState(ConnectionState.Connected);

            // Suscribir a todos los streams
            await SendRawAsync("""{"type":"subscribe","streams":["snapshot","log","livemap"]}""");

            // Arrancar loop de recepción en background
            _ = Task.Run(() => ReceiveLoopAsync(_cts.Token), _cts.Token);
        }
        catch (Exception ex)
        {
            LastError = ex.Message;
            SetState(ConnectionState.Disconnected);
        }
    }

    public async Task DisconnectAsync()
    {
        _cts.Cancel();
        if (_ws?.State == WebSocketState.Open)
        {
            try { await _ws.CloseAsync(WebSocketCloseStatus.NormalClosure, "bye", CancellationToken.None); }
            catch { /* ignorar */ }
        }
        SetState(ConnectionState.Disconnected);
    }

    // ── Envío de comandos ─────────────────────────────────────────────────

    public async Task SendCommandAsync(string command, Dictionary<string, object>? payload = null)
    {
        var msg = new BotCommand { Command = command, Payload = payload };
        var json = JsonSerializer.Serialize(msg, _jsonOpts);
        await SendRawAsync(json);
    }

    private async Task SendRawAsync(string json)
    {
        if (_ws?.State != WebSocketState.Open) return;

        await _sendLock.WaitAsync();
        try
        {
            var bytes = Encoding.UTF8.GetBytes(json);
            await _ws.SendAsync(bytes, WebSocketMessageType.Text, true, _cts.Token);
        }
        catch (Exception ex)
        {
            LastError = ex.Message;
        }
        finally
        {
            _sendLock.Release();
        }
    }

    // ── Loop de recepción ─────────────────────────────────────────────────

    private async Task ReceiveLoopAsync(CancellationToken ct)
    {
        var buffer = new byte[64 * 1024];
        var sb = new StringBuilder();

        try
        {
            while (!ct.IsCancellationRequested && _ws?.State == WebSocketState.Open)
            {
                sb.Clear();
                WebSocketReceiveResult result;

                do
                {
                    result = await _ws.ReceiveAsync(buffer, ct);
                    if (result.MessageType == WebSocketMessageType.Close) return;
                    sb.Append(Encoding.UTF8.GetString(buffer, 0, result.Count));
                }
                while (!result.EndOfMessage);

                var json = sb.ToString();
                DispatchMessage(json);
            }
        }
        catch (OperationCanceledException) { /* normal shutdown */ }
        catch (Exception ex)
        {
            LastError = ex.Message;
        }
        finally
        {
            SetState(ConnectionState.Disconnected);
        }
    }

    private void DispatchMessage(string json)
    {
        try
        {
            var envelope = JsonSerializer.Deserialize<WsEnvelope>(json, _jsonOpts);
            if (envelope is null) return;

            switch (envelope.Type)
            {
                case "bot.snapshot":
                    var snap = JsonSerializer.Deserialize<RuntimeSnapshot>(json, _jsonOpts);
                    if (snap is not null) SnapshotReceived?.Invoke(snap);
                    break;

                case "grid.livemap_snapshot":
                    var live = JsonSerializer.Deserialize<LiveMapSnapshot>(json, _jsonOpts);
                    if (live is not null) LiveMapReceived?.Invoke(live);
                    break;

                case "bot.log":
                    var log = JsonSerializer.Deserialize<LogLine>(json, _jsonOpts);
                    if (log is not null) LogReceived?.Invoke(log);
                    break;

                case "system.hello":
                    // Confirmación de conexión — ignorar o loggear
                    break;
            }
        }
        catch
        {
            // JSON malformado → ignorar
        }
    }

    // ── Helpers ───────────────────────────────────────────────────────────

    private void SetState(ConnectionState state)
    {
        State = state;
        ConnectionStateChanged?.Invoke(state);
    }

    public void Dispose()
    {
        _cts.Cancel();
        _cts.Dispose();
        _ws?.Dispose();
        _sendLock.Dispose();
    }
}

public enum ConnectionState { Disconnected, Connecting, Connected }
