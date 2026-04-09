using ControlCenter.ViewModels;
using Microsoft.Extensions.DependencyInjection;
using System.Windows;

namespace ControlCenter.Views;

public partial class MainWindow : Window
{
    public MainWindow()
    {
        InitializeComponent();
        DataContext = App.Services.GetRequiredService<MainViewModel>();
    }
}
