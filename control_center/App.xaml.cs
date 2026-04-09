using ControlCenter.Services;
using ControlCenter.ViewModels;
using Microsoft.Extensions.DependencyInjection;
using System.Windows;

namespace ControlCenter;

public partial class App : Application
{
    public static IServiceProvider Services { get; private set; } = null!;

    protected override void OnStartup(StartupEventArgs e)
    {
        base.OnStartup(e);

        var collection = new ServiceCollection();
        ConfigureServices(collection);
        Services = collection.BuildServiceProvider();
    }

    protected override void OnExit(ExitEventArgs e)
    {
        // Detener WebSocket limpiamente al cerrar
        var ws = Services.GetService<BotWebSocketService>();
        ws?.Dispose();
        base.OnExit(e);
    }

    private static void ConfigureServices(IServiceCollection services)
    {
        // Servicios singleton
        services.AddSingleton<BotWebSocketService>();
        services.AddSingleton<ConfigService>();

        // ViewModels singleton (compartidos entre vistas)
        services.AddSingleton<MainViewModel>();
        services.AddSingleton<DashboardViewModel>();
        services.AddSingleton<LiveMapViewModel>();
        services.AddSingleton<LogsViewModel>();
        services.AddSingleton<RoutesViewModel>();
        services.AddSingleton<CombatViewModel>();
        services.AddSingleton<SettingsViewModel>();
    }
}
