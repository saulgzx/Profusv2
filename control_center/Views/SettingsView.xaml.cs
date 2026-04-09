using ControlCenter.ViewModels;
using Microsoft.Extensions.DependencyInjection;
using System.Windows.Controls;

namespace ControlCenter.Views;

public partial class SettingsView : UserControl
{
    private SettingsViewModel Vm => (SettingsViewModel)DataContext;

    public SettingsView()
    {
        InitializeComponent();
        DataContext = App.Services.GetRequiredService<SettingsViewModel>();

        // PasswordBox no soporta binding estándar — sincronizar manualmente
        TokenBox.PasswordChanged += (_, _) => Vm.Token = TokenBox.Password;
        Vm.PropertyChanged += (_, e) =>
        {
            if (e.PropertyName == nameof(SettingsViewModel.Token)
                && TokenBox.Password != Vm.Token)
                TokenBox.Password = Vm.Token;
        };
    }
}
