using ControlCenter.ViewModels;
using Microsoft.Extensions.DependencyInjection;
using System.Windows.Controls;

namespace ControlCenter.Views;

public partial class CombatView : UserControl
{
    public CombatView()
    {
        InitializeComponent();
        DataContext = App.Services.GetRequiredService<CombatViewModel>();
    }
}
