using System.Text.Json.Serialization;

namespace ControlCenter.Models;

/// <summary>
/// Modelo de ruta JSON (routes/*.json). Cargado por RoutesViewModel.
/// </summary>
public sealed class RouteModel
{
    [JsonPropertyName("name")]
    public string Name { get; set; } = "";

    [JsonPropertyName("version")]
    public string Version { get; set; } = "2.0";

    [JsonPropertyName("description")]
    public string Description { get; set; } = "";

    [JsonPropertyName("mode")]
    public string Mode { get; set; } = "resource";

    [JsonPropertyName("maps")]
    public List<RouteMapNode> Maps { get; set; } = [];

    [JsonPropertyName("route_order")]
    public List<int> RouteOrder { get; set; } = [];

    [JsonPropertyName("bank")]
    public RouteBankConfig? Bank { get; set; }

    [JsonPropertyName("meta")]
    public RouteMeta? Meta { get; set; }
}

public sealed class RouteMapNode
{
    [JsonPropertyName("map_id")]
    public int MapId { get; set; }

    [JsonPropertyName("coords")]
    public string Coords { get; set; } = "";

    [JsonPropertyName("label")]
    public string Label { get; set; } = "";

    [JsonPropertyName("move")]
    public Dictionary<string, RouteMove> Move { get; set; } = [];
}

public sealed class RouteMove
{
    [JsonPropertyName("ratio")]
    public double[] Ratio { get; set; } = [0.5, 0.5];

    [JsonPropertyName("map_id")]
    public int MapId { get; set; }
}

public sealed class RouteBankConfig
{
    [JsonPropertyName("map_id")]
    public int MapId { get; set; }

    [JsonPropertyName("coords")]
    public string Coords { get; set; } = "";

    [JsonPropertyName("label")]
    public string Label { get; set; } = "";
}

public sealed class RouteMeta
{
    [JsonPropertyName("author")]
    public string Author { get; set; } = "";

    [JsonPropertyName("created")]
    public string Created { get; set; } = "";

    [JsonPropertyName("notes")]
    public string Notes { get; set; } = "";

    [JsonPropertyName("loop")]
    public bool Loop { get; set; } = true;
}
