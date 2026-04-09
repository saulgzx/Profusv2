using ControlCenter.Models;
using ControlCenter.ViewModels;
using Microsoft.Extensions.DependencyInjection;
using System.Collections.Specialized;
using System.Windows.Controls;

namespace ControlCenter.Views;

public partial class LogsView : UserControl
{
    private LogsViewModel Vm => (LogsViewModel)DataContext;

    public LogsView()
    {
        InitializeComponent();
        DataContext = App.Services.GetRequiredService<LogsViewModel>();

        // Auto-scroll cuando se añaden líneas
        Vm.FilteredLines.CollectionChanged += OnLinesChanged;
    }

    private void OnLinesChanged(object? sender, NotifyCollectionChangedEventArgs e)
    {
        if (!Vm.AutoScroll) return;
        if (LogList.Items.Count == 0) return;

        LogList.ScrollIntoView(LogList.Items[^1]);
    }
}
