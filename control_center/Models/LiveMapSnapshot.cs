using System.Text.Json.Serialization;

namespace ControlCenter.Models;

/// <summary>
/// Snapshot del LiveMap (posiciones de luchadores + recursos en el mapa actual).
/// Stream "livemap" desde el bot.
/// </summary>
public sealed class LiveMapSnapshot
{
    [JsonPropertyName("type")]
    public string Type { get; init; } = "grid.livemap_snapshot";

    [JsonPropertyName("ts")]
    public double Ts { get; init; }

    [JsonPropertyName("map_id")]
    public int MapId { get; init; }

    [JsonPropertyName("fighters")]
    public List<FighterInfo> Fighters { get; init; } = [];

    [JsonPropertyName("resources")]
    public List<ResourceInfo> Resources { get; init; } = [];

    [JsonPropertyName("grid_score")]
    public int GridScore { get; init; }

    [JsonPropertyName("cell_count")]
    public int CellCount { get; init; } = 560;

    [JsonPropertyName("origin")]
    public double[]? Origin { get; init; }

    [JsonPropertyName("slopes")]
    public SlopeInfo? Slopes { get; init; }

    [JsonPropertyName("map_actors")]
    public List<MapActorInfo> MapActors { get; init; } = [];

    [JsonPropertyName("calibration_method")]
    public string CalibrationMethod { get; init; } = "";

    [JsonPropertyName("calibration_sample_count")]
    public int CalibrationSampleCount { get; init; }

    [JsonPropertyName("calibration_rms_error")]
    public double CalibrationRmsError { get; init; }

    [JsonPropertyName("calibration_max_error")]
    public double CalibrationMaxError { get; init; }

    [JsonPropertyName("calibration_sample_cells")]
    public List<int> CalibrationSampleCells { get; init; } = [];
}

public sealed class FighterInfo
{
    [JsonPropertyName("actor_id")]
    public string ActorId { get; init; } = "";

    [JsonPropertyName("team_id")]
    public int TeamId { get; init; }

    [JsonPropertyName("entity_kind")]
    public string EntityKind { get; init; } = "";

    [JsonPropertyName("cell_id")]
    public int CellId { get; init; }

    [JsonPropertyName("screen_xy")]
    public double[]? ScreenXy { get; init; }

    [JsonPropertyName("hp")]
    public int Hp { get; init; }

    [JsonPropertyName("is_alive")]
    public bool IsAlive { get; init; } = true;

    /// <summary>true si este actor es el PJ controlado.</summary>
    public bool IsPlayer { get; set; }
}

public sealed class ResourceInfo
{
    [JsonPropertyName("cell_id")]
    public int CellId { get; init; }

    [JsonPropertyName("resource_name")]
    public string ResourceName { get; init; } = "";

    [JsonPropertyName("screen_xy")]
    public double[]? ScreenXy { get; init; }

    [JsonPropertyName("available")]
    public bool Available { get; init; }
}

public sealed class SlopeInfo
{
    [JsonPropertyName("col_x")]
    public double ColX { get; init; }

    [JsonPropertyName("col_y")]
    public double ColY { get; init; }

    [JsonPropertyName("row_x")]
    public double RowX { get; init; }

    [JsonPropertyName("row_y")]
    public double RowY { get; init; }
}

public sealed class MapActorInfo
{
    [JsonPropertyName("actor_id")]
    public string ActorId { get; init; } = "";

    [JsonPropertyName("entity_kind")]
    public string EntityKind { get; init; } = "";

    [JsonPropertyName("cell_id")]
    public int CellId { get; init; }

    [JsonPropertyName("direction")]
    public int Direction { get; init; }

    [JsonPropertyName("template_ids")]
    public List<int> TemplateIds { get; init; } = [];

    [JsonPropertyName("total_monsters")]
    public int TotalMonsters { get; init; }

    [JsonPropertyName("total_level")]
    public int TotalLevel { get; init; }

    [JsonPropertyName("levels")]
    public List<int> Levels { get; init; } = [];

    [JsonPropertyName("sprite_type")]
    public string SpriteType { get; init; } = "";

    [JsonPropertyName("extras")]
    public string Extras { get; init; } = "";

    [JsonPropertyName("grid_xy")]
    public List<int> GridXy { get; init; } = [];

    [JsonPropertyName("raw")]
    public string Raw { get; init; } = "";

    [JsonPropertyName("operation")]
    public string Operation { get; init; } = "+";
}
