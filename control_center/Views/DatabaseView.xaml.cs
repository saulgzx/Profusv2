using ControlCenter.ViewModels;
using Microsoft.Extensions.DependencyInjection;
using System.Windows.Controls;

namespace ControlCenter.Views;

public partial class DatabaseView : UserControl
{
    public DatabaseView()
    {
        InitializeComponent();
        DataContext = App.Services.GetRequiredService<DatabaseViewModel>();
    }
}
