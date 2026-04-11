using ControlCenter.Models;
using System.Globalization;
using System.Windows;
using System.Windows.Data;
using System.Windows.Media;

namespace ControlCenter.Converters;

/// <summary>bool → Visibility (true=Visible, false=Collapsed)</summary>
public sealed class BoolToVisibilityConverter : IValueConverter
{
    public object Convert(object value, Type targetType, object parameter, CultureInfo culture)
        => value is true ? Visibility.Visible : Visibility.Collapsed;

    public object ConvertBack(object value, Type targetType, object parameter, CultureInfo culture)
        => value is Visibility.Visible;
}

/// <summary>
/// LogLevel → SolidColorBrush.
/// DEBUG=#888, INFO=#EEE, WARNING=#FFCC44, ERROR=#FF4444
/// </summary>
public sealed class LevelToColorConverter : IValueConverter
{
    public object Convert(object value, Type targetType, object parameter, CultureInfo culture)
    {
        var color = value is LogLevel level ? level switch
        {
            LogLevel.Debug   => Color.FromRgb(0x88, 0x88, 0x88),
            LogLevel.Info    => Color.FromRgb(0xE8, 0xE8, 0xEE),
            LogLevel.Warning => Color.FromRgb(0xFF, 0xCC, 0x44),
            LogLevel.Error   => Color.FromRgb(0xFF, 0x44, 0x44),
            _ => Color.FromRgb(0xE8, 0xE8, 0xEE),
        } : Color.FromRgb(0xE8, 0xE8, 0xEE);

        return new SolidColorBrush(color);
    }

    public object ConvertBack(object value, Type targetType, object parameter, CultureInfo culture)
        => throw new NotSupportedException();
}

/// <summary>
/// bool → Color. ConverterParameter="RRGGBB_true|RRGGBB_false"
/// Ej: ConverterParameter="FF4444|888888"
/// </summary>
public sealed class BoolToColorConverter : IValueConverter
{
    public object Convert(object value, Type targetType, object parameter, CultureInfo culture)
    {
        var parts = (parameter as string)?.Split('|') ?? [];
        var hex   = value is true ? (parts.ElementAtOrDefault(0) ?? "44FF88")
                                  : (parts.ElementAtOrDefault(1) ?? "888888");
        return (Color)ColorConverter.ConvertFromString($"#{hex}");
    }

    public object ConvertBack(object value, Type targetType, object parameter, CultureInfo culture)
        => throw new NotSupportedException();
}

/// <summary>
/// bool → string. ConverterParameter="text_true|text_false"
/// </summary>
public sealed class BoolToTextConverter : IValueConverter
{
    public object Convert(object value, Type targetType, object parameter, CultureInfo culture)
    {
        var parts = (parameter as string)?.Split('|') ?? [];
        return value is true ? (parts.ElementAtOrDefault(0) ?? "Sí")
                             : (parts.ElementAtOrDefault(1) ?? "No");
    }

    public object ConvertBack(object value, Type targetType, object parameter, CultureInfo culture)
        => throw new NotSupportedException();
}

/// <summary>
/// object? → bool (true si NOT null). Para IsEnabled cuando ActiveRoute != null.
/// </summary>
public sealed class NullToBoolConverter : IValueConverter
{
    public object Convert(object? value, Type targetType, object parameter, CultureInfo culture)
        => value is not null;

    public object ConvertBack(object value, Type targetType, object parameter, CultureInfo culture)
        => throw new NotSupportedException();
}

/// <summary>
/// string hex ("#RRGGBB") → System.Windows.Media.Color.
/// Permite bindear propiedades string del ViewModel a Color= en SolidColorBrush.
/// FallbackValue: gris #888888.
/// </summary>
public sealed class StringToColorConverter : IValueConverter
{
    private static readonly Color _fallback = Color.FromRgb(0x88, 0x88, 0x88);

    public object Convert(object? value, Type targetType, object parameter, CultureInfo culture)
    {
        if (value is string hex && !string.IsNullOrWhiteSpace(hex))
        {
            try { return (Color)ColorConverter.ConvertFromString(hex); }
            catch { /* inválido → fallback */ }
        }
        return _fallback;
    }

    public object ConvertBack(object value, Type targetType, object parameter, CultureInfo culture)
        => throw new NotSupportedException();
}
