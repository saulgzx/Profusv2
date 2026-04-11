using ControlCenter.ViewModels;
using Microsoft.Extensions.DependencyInjection;
using System.Windows.Controls;

namespace ControlCenter.Views;

public partial class SnifferView : UserControl
{
    public SnifferView()
    {
        InitializeComponent();
        DataContext = App.Services.GetRequiredService<SnifferViewModel>();
    }
}
