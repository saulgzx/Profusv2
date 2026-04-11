using ControlCenter.Models;
using ControlCenter.Services;
using CommunityToolkit.Mvvm.ComponentModel;
using CommunityToolkit.Mvvm.Input;
using System.Collections.ObjectModel;
using System.Windows;

namespace ControlCenter.ViewModels;

/// <summary>
/// Base de datos de entidades vistas durante la sesion.
/// Acumula Players, Mobs y NPCs de todos los mapas visitados y
/// permite guardar nombres manuales para template IDs y actor IDs.
/// </summary>
public partial class DatabaseViewModel : ObservableObject
{
    private readonly ConfigService _cfg;

    public ObservableCollection<PlayerEntry> Players { get; } = [];
    public ObservableCollection<MobEntry> Mobs { get; } = [];
    public ObservableCollection<NpcEntry> Npcs { get; } = [];
    public ObservableCollection<ManualMobEntry> ManualMobs { get; } = [];
    public ObservableCollection<ManualPlayerEntry> ManualPlayers { get; } = [];

    [ObservableProperty] private int _playerCount;
    [ObservableProperty] private int _mobCount;
    [ObservableProperty] private int _npcCount;
    [ObservableProperty] private string _lastUpdate = "-";
    [ObservableProperty] private string _databaseStatus = "Sin cambios";

    [ObservableProperty] private string _manualMobTemplateId = "";
    [ObservableProperty] private string _manualMobName = "";
    [ObservableProperty] private string _manualPlayerActorId = "";
    [ObservableProperty] private string _manualPlayerName = "";
    [ObservableProperty] private bool _manualPlayerEnabled = true;

    private readonly Dictionary<string, PlayerEntry> _playerIndex = [];
    private readonly Dictionary<string, MobEntry> _mobIndex = [];
    private readonly Dictionary<string, NpcEntry> _npcIndex = [];

    public DatabaseViewModel(ConfigService cfg)
    {
        _cfg = cfg;
        ReloadManualDatabase();
    }

    public void ApplySnapshot(LiveMapSnapshot snap)
    {
        Application.Current.Dispatcher.Invoke(() =>
        {
            bool changed = false;

            foreach (var actor in snap.MapActors)
                changed |= ProcessActor(actor, snap.MapId);

            if (changed)
            {
                PlayerCount = Players.Count;
                MobCount = Mobs.Count;
                NpcCount = Npcs.Count;
                LastUpdate = DateTime.Now.ToString("HH:mm:ss");
            }
        });
    }

    private bool ProcessActor(MapActorInfo actor, int mapId)
    {
        var kind = ClassifyMapActor(actor);
        return kind switch
        {
            "mob_group" => ProcessMob(actor, mapId),
            "npc" => ProcessNpc(actor, ResolveNpcName(actor), mapId),
            "player" => ProcessPlayer(actor, ResolvePlayerName(actor), mapId),
            "other" => ProcessOther(actor, mapId),
            _ => false,
        };
    }

    private bool ProcessMob(MapActorInfo actor, int mapId)
    {
        var key = $"{mapId}_{string.Join(",", actor.TemplateIds)}_{actor.ActorId}";
        var templateStr = actor.TemplateIds.Count > 0 ? string.Join(", ", actor.TemplateIds) : actor.ActorId;
        var levelsStr = actor.Levels.Count > 0 ? string.Join(", ", actor.Levels) : "-";
        var displayName = ResolveMobName(actor.TemplateIds);

        if (_mobIndex.TryGetValue(key, out var existing))
        {
            bool changed = false;
            if (existing.Cell != actor.CellId)
            {
                existing.Cell = actor.CellId;
                changed = true;
            }
            if (existing.MapId != mapId)
            {
                existing.MapId = mapId;
                changed = true;
            }
            if (existing.Levels != levelsStr)
            {
                existing.Levels = levelsStr;
                changed = true;
            }
            if (existing.DisplayName != displayName)
            {
                existing.DisplayName = displayName;
                changed = true;
            }
            if (changed)
                existing.LastSeen = DateTime.Now.ToString("HH:mm:ss");
            return changed;
        }

        var entry = new MobEntry
        {
            ActorId = actor.ActorId,
            DisplayName = displayName,
            TemplateIds = templateStr,
            Levels = levelsStr,
            TotalLevel = actor.TotalLevel,
            Count = actor.TotalMonsters,
            Cell = actor.CellId,
            MapId = mapId,
            LastSeen = DateTime.Now.ToString("HH:mm:ss"),
        };
        _mobIndex[key] = entry;
        Mobs.Add(entry);
        return true;
    }

    private bool ProcessOther(MapActorInfo actor, int mapId)
    {
        var playerName = ResolvePlayerName(actor);
        if (IsLikelyNpc(actor.ActorId, playerName, actor.Extras))
            return ProcessNpc(actor, ResolveNpcName(actor), mapId);
        return ProcessPlayer(actor, playerName, mapId);
    }

    private bool ProcessPlayer(MapActorInfo actor, string name, int mapId)
    {
        if (_playerIndex.TryGetValue(actor.ActorId, out var existing))
        {
            bool changed = false;
            if (existing.Name != name)
            {
                existing.Name = name;
                changed = true;
            }
            if (existing.Enabled != ResolvePlayerEnabled(actor.ActorId))
            {
                existing.Enabled = ResolvePlayerEnabled(actor.ActorId);
                changed = true;
            }
            if (existing.Cell != actor.CellId)
            {
                existing.Cell = actor.CellId;
                changed = true;
            }
            if (existing.MapId != mapId)
            {
                existing.MapId = mapId;
                changed = true;
            }
            if (changed)
                existing.LastSeen = DateTime.Now.ToString("HH:mm:ss");
            return changed;
        }

        var entry = new PlayerEntry
        {
            ActorId = actor.ActorId,
            Name = name,
            Enabled = ResolvePlayerEnabled(actor.ActorId),
            Cell = actor.CellId,
            MapId = mapId,
            LastSeen = DateTime.Now.ToString("HH:mm:ss"),
        };
        _playerIndex[actor.ActorId] = entry;
        Players.Add(entry);
        return true;
    }

    private bool ProcessNpc(MapActorInfo actor, string name, int mapId)
    {
        var key = $"{mapId}_{actor.ActorId}";
        if (_npcIndex.TryGetValue(key, out var existing))
        {
            bool changed = false;
            if (existing.Name != name)
            {
                existing.Name = name;
                changed = true;
            }
            if (existing.Extras != actor.Extras)
            {
                existing.Extras = actor.Extras;
                changed = true;
            }
            if (existing.Cell != actor.CellId)
            {
                existing.Cell = actor.CellId;
                changed = true;
            }
            if (changed)
                existing.LastSeen = DateTime.Now.ToString("HH:mm:ss");
            return changed;
        }

        var entry = new NpcEntry
        {
            ActorId = actor.ActorId,
            Name = name,
            Extras = actor.Extras,
            Cell = actor.CellId,
            MapId = mapId,
            LastSeen = DateTime.Now.ToString("HH:mm:ss"),
        };
        _npcIndex[key] = entry;
        Npcs.Add(entry);
        return true;
    }

    [RelayCommand]
    private void ClearAll()
    {
        Players.Clear();
        _playerIndex.Clear();
        Mobs.Clear();
        _mobIndex.Clear();
        Npcs.Clear();
        _npcIndex.Clear();
        PlayerCount = 0;
        MobCount = 0;
        NpcCount = 0;
        LastUpdate = "-";
    }

    [RelayCommand]
    private void ClearPlayers()
    {
        Players.Clear();
        _playerIndex.Clear();
        PlayerCount = 0;
    }

    [RelayCommand]
    private void ClearMobs()
    {
        Mobs.Clear();
        _mobIndex.Clear();
        MobCount = 0;
    }

    [RelayCommand]
    private void ClearNpcs()
    {
        Npcs.Clear();
        _npcIndex.Clear();
        NpcCount = 0;
    }

    [RelayCommand]
    private void SaveMobDatabaseEntry()
    {
        var templateId = (ManualMobTemplateId ?? "").Trim();
        var name = (ManualMobName ?? "").Trim();

        if (!int.TryParse(templateId, out _) || string.IsNullOrWhiteSpace(name))
        {
            DatabaseStatus = "Mob invalido";
            return;
        }

        _cfg.Settings.MobDatabase[templateId] = name;
        _cfg.Save();
        ReloadManualDatabase();
        RefreshResolvedNames();
        DatabaseStatus = $"Mob guardado: {templateId}";
    }

    [RelayCommand]
    private void SavePlayerDatabaseEntry()
    {
        var actorId = (ManualPlayerActorId ?? "").Trim();
        var name = (ManualPlayerName ?? "").Trim();

        if (!int.TryParse(actorId, out var parsed) || parsed <= 0 || string.IsNullOrWhiteSpace(name))
        {
            DatabaseStatus = "Player invalido";
            return;
        }

        _cfg.Settings.PlayerDatabase[actorId] = new PlayerDatabaseEntry
        {
            Name = name,
            Enabled = ManualPlayerEnabled,
        };
        _cfg.Save();
        ReloadManualDatabase();
        RefreshResolvedNames();
        DatabaseStatus = $"Player guardado: {actorId}";
    }

    [RelayCommand]
    private void RemoveMobDatabaseEntry(string? templateId)
    {
        var key = (templateId ?? ManualMobTemplateId ?? "").Trim();
        if (string.IsNullOrWhiteSpace(key))
            return;
        if (_cfg.Settings.MobDatabase.Remove(key))
        {
            _cfg.Save();
            ReloadManualDatabase();
            RefreshResolvedNames();
            DatabaseStatus = $"Mob eliminado: {key}";
        }
    }

    [RelayCommand]
    private void RemovePlayerDatabaseEntry(string? actorId)
    {
        var key = (actorId ?? ManualPlayerActorId ?? "").Trim();
        if (string.IsNullOrWhiteSpace(key))
            return;
        if (_cfg.Settings.PlayerDatabase.Remove(key))
        {
            _cfg.Save();
            ReloadManualDatabase();
            RefreshResolvedNames();
            DatabaseStatus = $"Player eliminado: {key}";
        }
    }

    [RelayCommand]
    private void ReloadManualDatabase()
    {
        ManualMobs.Clear();
        foreach (var pair in _cfg.Settings.MobDatabase.OrderBy(pair => ParseSortKey(pair.Key)))
        {
            ManualMobs.Add(new ManualMobEntry
            {
                TemplateId = pair.Key,
                Name = pair.Value,
            });
        }

        ManualPlayers.Clear();
        foreach (var pair in _cfg.Settings.PlayerDatabase.OrderBy(pair => ParseSortKey(pair.Key)))
        {
            ManualPlayers.Add(new ManualPlayerEntry
            {
                ActorId = pair.Key,
                Name = pair.Value.Name,
                Enabled = pair.Value.Enabled,
            });
        }
    }

    private string ResolveMobName(IReadOnlyList<int> templateIds)
    {
        foreach (var templateId in templateIds)
        {
            if (_cfg.Settings.MobDatabase.TryGetValue(templateId.ToString(), out var name) && !string.IsNullOrWhiteSpace(name))
                return name;
        }
        return templateIds.Count > 0 ? $"T{templateIds[0]}" : "-";
    }

    private string ResolvePlayerName(MapActorInfo actor)
    {
        if (_cfg.Settings.PlayerDatabase.TryGetValue(actor.ActorId, out var saved) && !string.IsNullOrWhiteSpace(saved.Name))
            return saved.Name;
        return ExtractName(actor.Extras);
    }

    private string ResolveNpcName(MapActorInfo actor)
    {
        var extracted = ExtractName(actor.Extras);
        return extracted == "-" ? $"NPC {actor.ActorId}" : extracted;
    }

    private bool ResolvePlayerEnabled(string actorId)
    {
        return !_cfg.Settings.PlayerDatabase.TryGetValue(actorId, out var saved) || saved.Enabled;
    }

    private void RefreshResolvedNames()
    {
        foreach (var player in Players)
        {
            if (_cfg.Settings.PlayerDatabase.TryGetValue(player.ActorId, out var saved) && !string.IsNullOrWhiteSpace(saved.Name))
                player.Name = saved.Name;
            player.Enabled = ResolvePlayerEnabled(player.ActorId);
        }

        foreach (var mob in Mobs)
        {
            var ids = mob.TemplateIds
                .Split(',', StringSplitOptions.RemoveEmptyEntries | StringSplitOptions.TrimEntries)
                .Select(value => int.TryParse(value, out var parsed) ? parsed : -1)
                .Where(value => value >= 0)
                .ToList();
            mob.DisplayName = ResolveMobName(ids);
        }
    }

    private static string ExtractName(string extras)
    {
        if (string.IsNullOrWhiteSpace(extras))
            return "-";
        var firstPart = extras.Split(';')[0].Trim();
        if (string.IsNullOrWhiteSpace(firstPart) || int.TryParse(firstPart, out _))
            return "-";
        return firstPart;
    }

    private static bool IsLikelyNpc(string actorId, string name, string extras)
    {
        if (int.TryParse(actorId, out var id) && id > 0 && id < 10000)
            return true;
        if (name == "-" && !string.IsNullOrWhiteSpace(extras))
            return true;
        return false;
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
            if (actorId >= 10000 && LooksLikePlayerName(actor.Extras))
                return "player";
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

    private static int ParseSortKey(string value)
    {
        return int.TryParse(value, out var parsed) ? parsed : int.MaxValue;
    }
}

public sealed class PlayerEntry : ObservableObject
{
    public string ActorId { get; init; } = "";

    private string _name = "-";
    private bool _enabled = true;
    private int _cell;
    private int _mapId;
    private string _lastSeen = "";

    public string Name { get => _name; set => SetProperty(ref _name, value); }
    public bool Enabled { get => _enabled; set => SetProperty(ref _enabled, value); }
    public int Cell { get => _cell; set => SetProperty(ref _cell, value); }
    public int MapId { get => _mapId; set => SetProperty(ref _mapId, value); }
    public string LastSeen { get => _lastSeen; set => SetProperty(ref _lastSeen, value); }
}

public sealed class MobEntry : ObservableObject
{
    public string ActorId { get; init; } = "";
    public string TemplateIds { get; init; } = "";
    public int TotalLevel { get; init; }
    public int Count { get; init; }

    private string _displayName = "-";
    private string _levels = "";
    private int _cell;
    private int _mapId;
    private string _lastSeen = "";

    public string DisplayName { get => _displayName; set => SetProperty(ref _displayName, value); }
    public string Levels { get => _levels; set => SetProperty(ref _levels, value); }
    public int Cell { get => _cell; set => SetProperty(ref _cell, value); }
    public int MapId { get => _mapId; set => SetProperty(ref _mapId, value); }
    public string LastSeen { get => _lastSeen; set => SetProperty(ref _lastSeen, value); }
}

public sealed class NpcEntry : ObservableObject
{
    public string ActorId { get; init; } = "";

    private string _name = "-";
    private string _extras = "";
    private int _cell;
    private int _mapId;
    private string _lastSeen = "";

    public string Name { get => _name; set => SetProperty(ref _name, value); }
    public string Extras { get => _extras; set => SetProperty(ref _extras, value); }
    public int Cell { get => _cell; set => SetProperty(ref _cell, value); }
    public int MapId { get => _mapId; set => SetProperty(ref _mapId, value); }
    public string LastSeen { get => _lastSeen; set => SetProperty(ref _lastSeen, value); }
}

public sealed class ManualMobEntry
{
    public string TemplateId { get; init; } = "";
    public string Name { get; init; } = "";
}

public sealed class ManualPlayerEntry
{
    public string ActorId { get; init; } = "";
    public string Name { get; init; } = "";
    public bool Enabled { get; init; } = true;
}
