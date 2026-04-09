using ControlCenter.ViewModels;
using Microsoft.Extensions.DependencyInjection;
using System.Windows.Controls;

namespace ControlCenter.Views;

public partial class RoutesView : UserControl
{
    public RoutesView()
    {
        InitializeComponent();
        DataContext = App.Services.GetRequiredService<RoutesViewModel>();
    }
}
