using ControlCenter.ViewModels;
using Microsoft.Extensions.DependencyInjection;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Input;
using System.Windows.Media;
using System.Windows.Shapes;

namespace ControlCenter.Views;

public partial class LiveMapView : UserControl
{
    private LiveMapViewModel Vm => (LiveMapViewModel)DataContext;

    private const int MAP_WIDTH = 15;
    private const double ISO_RATIO = 0.47;

    private static readonly SolidColorBrush CellFill = new(Color.FromRgb(0x1c, 0x24, 0x38));
    private static readonly SolidColorBrush CellStroke = new(Color.FromRgb(0x2a, 0x3a, 0x50));
    private static readonly SolidColorBrush PlayerFill = new(Color.FromRgb(0x1a, 0x3a, 0x5c));
    private static readonly SolidColorBrush PlayerStroke = new(Color.FromRgb(0x44, 0xAA, 0xFF));
    private static readonly SolidColorBrush EnemyFill = new(Color.FromRgb(0x4c, 0x1a, 0x1a));
    private static readonly SolidColorBrush EnemyStroke = new(Color.FromRgb(0xFF, 0x44, 0x44));
    private static readonly SolidColorBrush OtherFill = new(Color.FromRgb(0x1a, 0x2c, 0x4c));
    private static readonly SolidColorBrush OtherStroke = new(Color.FromRgb(0x44, 0x88, 0xFF));
    private static readonly SolidColorBrush NpcFill = new(Color.FromRgb(0x4a, 0x3d, 0x14));
    private static readonly SolidColorBrush NpcStroke = new(Color.FromRgb(0xFF, 0xCC, 0x44));
    private static readonly SolidColorBrush ResFill = new(Color.FromRgb(0x1a, 0x3a, 0x28));
    private static readonly SolidColorBrush ResStroke = new(Color.FromRgb(0x44, 0xFF, 0x88));
    private static readonly SolidColorBrush ResDoneFill = new(Color.FromRgb(0x22, 0x22, 0x22));
    private static readonly SolidColorBrush ResDoneStroke = new(Color.FromRgb(0x44, 0x44, 0x44));
    private static readonly SolidColorBrush SampleStroke = new(Color.FromRgb(0x4D, 0xD0, 0xE1));

    private readonly Dictionary<int, CellVisualInfo> _cellVisuals = [];

    public LiveMapView()
    {
        InitializeComponent();
        DataContext = App.Services.GetRequiredService<LiveMapViewModel>();
        Vm.RedrawRequested += RedrawAll;
        Vm.PropertyChanged += (_, e) =>
        {
            if (e.PropertyName is nameof(LiveMapViewModel.GridVisible)
                or nameof(LiveMapViewModel.FightersVisible)
                or nameof(LiveMapViewModel.ResourcesVisible)
                or nameof(LiveMapViewModel.ZoomLevel)
                or nameof(LiveMapViewModel.SelectedCellId))
            {
                RedrawAll();
            }
        };
    }

    private void MapCanvas_SizeChanged(object sender, SizeChangedEventArgs e)
    {
        Vm.CanvasWidth = e.NewSize.Width;
        Vm.CanvasHeight = e.NewSize.Height;
        RedrawAll();
    }

    private void MapCanvas_MouseLeftButtonDown(object sender, MouseButtonEventArgs e)
    {
        var point = e.GetPosition(MapCanvas);
        foreach (var (cellId, info) in _cellVisuals)
        {
            if (IsInsideDiamond(point, info.CenterX, info.CenterY, info.MidW, info.MidH))
            {
                Vm.SetSelectedCell(cellId);
                break;
            }
        }
    }

    private void RedrawAll()
    {
        MapCanvas.Children.Clear();
        _cellVisuals.Clear();

        double canvasW = MapCanvas.ActualWidth;
        double canvasH = MapCanvas.ActualHeight;
        if (canvasW < 20 || canvasH < 20)
            return;

        var fighterMap = new Dictionary<int, FighterVm>();
        foreach (var fighter in Vm.Fighters)
            fighterMap[fighter.CellId] = fighter;

        var resourceMap = new Dictionary<int, ResourceVm>();
        foreach (var resource in Vm.Resources)
            resourceMap[resource.CellId] = resource;

        int minGx = int.MaxValue;
        int maxGx = int.MinValue;
        int minGy = int.MaxValue;
        int maxGy = int.MinValue;
        for (int cellId = 0; cellId < Vm.CellCount; cellId++)
        {
            var (gx, gy) = CellIdToGrid(cellId);
            minGx = Math.Min(minGx, gx);
            maxGx = Math.Max(maxGx, gx);
            minGy = Math.Min(minGy, gy);
            maxGy = Math.Max(maxGy, gy);
        }

        const double margin = 16.0;
        double usableW = canvasW - margin * 2;
        double usableH = canvasH - margin * 2;
        double isoXRange = (maxGx - minGy) - (minGx - maxGy);
        double isoYRange = (maxGx + maxGy) - (minGx + minGy);

        double midW = Math.Min(usableW / isoXRange, usableH / (isoYRange * ISO_RATIO));
        midW *= Vm.ZoomLevel;
        double midH = midW * ISO_RATIO;

        double isoXmin = (minGx - maxGy) * midW;
        double isoYmin = (minGx + minGy) * midH;
        double ox = margin + (-isoXmin) + (usableW - isoXRange * midW) / 2.0;
        double oy = margin + (-isoYmin) + (usableH - isoYRange * midH) / 2.0;

        for (int cellId = 0; cellId < Vm.CellCount; cellId++)
        {
            var (gx, gy) = CellIdToGrid(cellId);
            double cx = ox + (gx - gy) * midW;
            double cy = oy + (gx + gy) * midH;
            _cellVisuals[cellId] = new CellVisualInfo(cx, cy, midW, midH);

            fighterMap.TryGetValue(cellId, out var fighter);
            resourceMap.TryGetValue(cellId, out var resource);

            bool hasFighter = Vm.FightersVisible && fighter is not null;
            bool hasResource = Vm.ResourcesVisible && resource is not null;

            Brush fill;
            Brush stroke;
            double strokeThickness;
            if (hasFighter)
            {
                if (fighter!.IsPlayer)
                {
                    fill = PlayerFill;
                    stroke = PlayerStroke;
                }
                else if (fighter.IsNpc)
                {
                    fill = NpcFill;
                    stroke = NpcStroke;
                }
                else if (fighter.IsMob)
                {
                    fill = EnemyFill;
                    stroke = EnemyStroke;
                }
                else
                {
                    fill = OtherFill;
                    stroke = OtherStroke;
                }
                strokeThickness = 1.5;
            }
            else if (hasResource)
            {
                fill = resource!.Available ? ResFill : ResDoneFill;
                stroke = resource.Available ? ResStroke : ResDoneStroke;
                strokeThickness = 1.0;
            }
            else
            {
                if (!Vm.GridVisible)
                    continue;
                fill = CellFill;
                stroke = CellStroke;
                strokeThickness = 0.5;
            }

            if (Vm.HasCalibrationSample(cellId))
            {
                stroke = SampleStroke;
                strokeThickness = Math.Max(strokeThickness, 2.0);
            }
            if (Vm.SelectedCellId == cellId)
            {
                stroke = Brushes.White;
                strokeThickness = Math.Max(strokeThickness, 2.6);
            }

            var poly = new Polygon
            {
                Points = new PointCollection
                {
                    new(cx - midW, cy),
                    new(cx, cy - midH),
                    new(cx + midW, cy),
                    new(cx, cy + midH),
                },
                Fill = fill,
                Stroke = stroke,
                StrokeThickness = strokeThickness,
            };
            MapCanvas.Children.Add(poly);

            if (hasFighter && midW > 12)
            {
                var label = new TextBlock
                {
                    Text = fighter!.Label,
                    FontSize = Math.Max(7, midW * 0.5),
                    Foreground = Brushes.White,
                    FontWeight = FontWeights.Bold,
                };
                Canvas.SetLeft(label, cx - midW * 0.4);
                Canvas.SetTop(label, cy - midH * 0.7);
                MapCanvas.Children.Add(label);
            }
        }
    }

    private static bool IsInsideDiamond(Point point, double cx, double cy, double midW, double midH)
    {
        if (midW <= 0 || midH <= 0)
            return false;
        double dx = Math.Abs(point.X - cx);
        double dy = Math.Abs(point.Y - cy);
        return (dx / midW) + (dy / midH) <= 1.0;
    }

    private static (int gx, int gy) CellIdToGrid(int cellId)
    {
        int rowBlock = cellId / ((MAP_WIDTH * 2) - 1);
        int rowOffset = cellId - rowBlock * ((MAP_WIDTH * 2) - 1);
        int gy = rowBlock - (rowOffset % MAP_WIDTH);
        int gx = (cellId - (MAP_WIDTH - 1) * gy) / MAP_WIDTH;
        return (gx, gy);
    }

    private readonly record struct CellVisualInfo(double CenterX, double CenterY, double MidW, double MidH);
}
