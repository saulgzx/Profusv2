using ControlCenter.Models;
using ControlCenter.Services;
using CommunityToolkit.Mvvm.ComponentModel;
using CommunityToolkit.Mvvm.Input;
using System.Collections.ObjectModel;
using System.IO;

namespace ControlCenter.ViewModels;

/// <summary>
/// ViewModel del panel de logs. Mantiene una cola circular de LogLine
/// con filtrado por nivel y tag.
/// </summary>
public partial class LogsViewModel : ObservableObject
{
    private readonly ConfigService _cfg;
    private readonly List<LogLine> _allLines = [];

    public ObservableCollection<LogLine> FilteredLines { get; } = [];

    // ── Filtros ───────────────────────────────────────────────────────────
    [ObservableProperty] private string _searchText = "";
    [ObservableProperty] private bool _showDebug    = false;
    [ObservableProperty] private bool _showInfo     = true;
    [ObservableProperty] private bool _showWarning  = true;
    [ObservableProperty] private bool _showError    = true;
    [ObservableProperty] private bool _autoScroll   = true;
    [ObservableProperty] private string _selectedTag = "Todos";

    public string[] AvailableTags { get; } =
        ["Todos", "FAR", "CMB", "NAV", "GRD", "SNF", "VIS", "BNK", "SAF", "EXC"];

    public LogsViewModel(ConfigService cfg)
    {
        _cfg = cfg;
    }

    // ── Entrada de logs ───────────────────────────────────────────────────

    public void AddLine(LogLine line)
    {
        _allLines.Add(line);

        // Limitar buffer total
        int maxLines = _cfg.Settings.LogMaxLines;
        while (_allLines.Count > maxLines)
            _allLines.RemoveAt(0);

        if (Matches(line))
            FilteredLines.Add(line);

        while (FilteredLines.Count > maxLines)
            FilteredLines.RemoveAt(0);
    }

    // ── Comandos ──────────────────────────────────────────────────────────

    [RelayCommand]
    private void ClearLogs()
    {
        _allLines.Clear();
        FilteredLines.Clear();
    }

    [RelayCommand]
    private void ExportLogs()
    {
        var path = Path.Combine(
            Environment.GetFolderPath(Environment.SpecialFolder.Desktop),
            $"profus_log_{DateTime.Now:yyyyMMdd_HHmmss}.txt");

        File.WriteAllLines(path, _allLines.Select(l =>
            $"[{l.FormattedTime}] {l.Level,-7} [{l.Tag}] {l.Message}"));
    }

    [RelayCommand]
    private void ApplyFilter() => RefreshFilter();

    // ── Filtrado ──────────────────────────────────────────────────────────

    partial void OnSearchTextChanged(string value)    => RefreshFilter();
    partial void OnSelectedTagChanged(string value)   => RefreshFilter();
    partial void OnShowDebugChanged(bool value)       => RefreshFilter();
    partial void OnShowInfoChanged(bool value)        => RefreshFilter();
    partial void OnShowWarningChanged(bool value)     => RefreshFilter();
    partial void OnShowErrorChanged(bool value)       => RefreshFilter();

    private void RefreshFilter()
    {
        FilteredLines.Clear();
        foreach (var line in _allLines.Where(Matches))
            FilteredLines.Add(line);
    }

    private bool Matches(LogLine line)
    {
        // Filtro por nivel
        bool levelOk = line.ParsedLevel switch
        {
            Models.LogLevel.Debug   => ShowDebug,
            Models.LogLevel.Info    => ShowInfo,
            Models.LogLevel.Warning => ShowWarning,
            Models.LogLevel.Error   => ShowError,
            _ => true,
        };
        if (!levelOk) return false;

        // Filtro por tag
        if (SelectedTag != "Todos" && line.Tag != SelectedTag)
            return false;

        // Búsqueda de texto
        if (!string.IsNullOrWhiteSpace(SearchText)
            && !line.Message.Contains(SearchText, StringComparison.OrdinalIgnoreCase))
            return false;

        return true;
    }
}
