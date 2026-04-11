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
        var ws = Services.GetService<BotWebSocketService>();
        ws?.Dispose();
        base.OnExit(e);
    }

    private static void ConfigureServices(IServiceCollection services)
    {
        services.AddSingleton<BotWebSocketService>();
        services.AddSingleton<ConfigService>();

        services.AddSingleton<MainViewModel>();
        services.AddSingleton<DashboardViewModel>();
        services.AddSingleton<LiveMapViewModel>();
        services.AddSingleton<SnifferViewModel>();
        services.AddSingleton<LogsViewModel>();
        services.AddSingleton<RoutesViewModel>();
        services.AddSingleton<CombatViewModel>();
        services.AddSingleton<DatabaseViewModel>();
        services.AddSingleton<SettingsViewModel>();
    }
}
