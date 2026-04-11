using ControlCenter.Models;
using ControlCenter.Services;
using CommunityToolkit.Mvvm.ComponentModel;
using System.Collections.ObjectModel;
using System.Linq;
using System.Windows;

namespace ControlCenter.ViewModels;

public partial class SnifferViewModel : ObservableObject
{
    public ObservableCollection<SnifferEventInfo> RecentEvents { get; } = [];
    public ObservableCollection<MapActorInfo> MapActors { get; } = [];

    [ObservableProperty] private bool _running;
    [ObservableProperty] private int _packetsCaptured;
    [ObservableProperty] private int _eventsEmitted;
    [ObservableProperty] private int _mapId;
    [ObservableProperty] private string _actorId = "";
    [ObservableProperty] private string _lastPacketType = "";
    [ObservableProperty] private string _statusText = "Sin datos";
    [ObservableProperty] private string _statusColor = "#888888";
    [ObservableProperty] private string _errorText = "";
    [ObservableProperty] private string _summaryText = "Bot detenido";

    public SnifferViewModel(BotWebSocketService ws)
    {
        ws.SnapshotReceived += OnSnapshotReceived;
        ws.LiveMapReceived += OnLiveMapReceived;
    }

    private void OnSnapshotReceived(RuntimeSnapshot snap)
    {
        Application.Current.Dispatcher.Invoke(() =>
        {
            Running = snap.SnifferRunning;
            PacketsCaptured = snap.SnifferPacketsCaptured;
            EventsEmitted = snap.SnifferEventsEmitted;
            ActorId = snap.SnifferActorId;
            LastPacketType = snap.SnifferLastPacketType;
            ErrorText = snap.SnifferError;

            StatusText = snap.SnifferRunning
                ? "Activo"
                : (string.IsNullOrWhiteSpace(snap.SnifferError) ? "Inactivo" : "Error");
            StatusColor = snap.SnifferRunning
                ? "#44FF88"
                : (string.IsNullOrWhiteSpace(snap.SnifferError) ? "#FFCC44" : "#FF4444");

            RecentEvents.Clear();
            foreach (var item in snap.SnifferRecentEvents.OrderByDescending(e => e.Ts).Take(20))
                RecentEvents.Add(item);

            SummaryText = BuildSummary();
        });
    }

    private void OnLiveMapReceived(LiveMapSnapshot snap)
    {
        Application.Current.Dispatcher.Invoke(() =>
        {
            MapId = snap.MapId;

            MapActors.Clear();
            foreach (var item in snap.MapActors)
                MapActors.Add(item);

            SummaryText = BuildSummary();
        });
    }

    private string BuildSummary()
    {
        var actor = string.IsNullOrWhiteSpace(ActorId) ? "?" : ActorId;
        var map = MapId > 0 ? MapId.ToString() : "?";
        var state = Running ? "activo" : "inactivo";
        return $"sniffer={state} | map_id={map} | actor={actor} | entidades={MapActors.Count} | eventos={RecentEvents.Count}";
    }
}
