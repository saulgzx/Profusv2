using ControlCenter.ViewModels;
using Microsoft.Extensions.DependencyInjection;
using System.Windows.Controls;

namespace ControlCenter.Views;

public partial class LiveMapView : UserControl
{
    private LiveMapViewModel Vm => (LiveMapViewModel)DataContext;

    public LiveMapView()
    {
        InitializeComponent();
        DataContext = App.Services.GetRequiredService<LiveMapViewModel>();
    }

    private void MapCanvas_SizeChanged(object sender, System.Windows.SizeChangedEventArgs e)
    {
        Vm.CanvasWidth  = e.NewSize.Width;
        Vm.CanvasHeight = e.NewSize.Height;
    }
}
