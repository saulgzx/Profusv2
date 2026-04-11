using ControlCenter.Converters;
using ControlCenter.Models;
using System.Globalization;
using System.Windows;
using System.Windows.Media;
using Xunit;

namespace ControlCenter.Tests;

public class BoolToVisibilityConverterTests
{
    private readonly BoolToVisibilityConverter _conv = new();

    [Fact]
    public void True_Returns_Visible()
        => Assert.Equal(Visibility.Visible, _conv.Convert(true, typeof(Visibility), null!, CultureInfo.InvariantCulture));

    [Fact]
    public void False_Returns_Collapsed()
        => Assert.Equal(Visibility.Collapsed, _conv.Convert(false, typeof(Visibility), null!, CultureInfo.InvariantCulture));

    [Fact]
    public void Null_Returns_Collapsed()
        => Assert.Equal(Visibility.Collapsed, _conv.Convert(null!, typeof(Visibility), null!, CultureInfo.InvariantCulture));

    [Fact]
    public void ConvertBack_Visible_Returns_True()
        => Assert.Equal(true, _conv.ConvertBack(Visibility.Visible, typeof(bool), null!, CultureInfo.InvariantCulture));

    [Fact]
    public void ConvertBack_Collapsed_Returns_False()
        => Assert.Equal(false, _conv.ConvertBack(Visibility.Collapsed, typeof(bool), null!, CultureInfo.InvariantCulture));
}

public class BoolToColorConverterTests
{
    private readonly BoolToColorConverter _conv = new();

    [Fact]
    public void True_Returns_First_Color()
    {
        var result = (Color)_conv.Convert(true, typeof(Color), "44FF88|888888", CultureInfo.InvariantCulture);
        Assert.Equal(Color.FromRgb(0x44, 0xFF, 0x88), result);
    }

    [Fact]
    public void False_Returns_Second_Color()
    {
        var result = (Color)_conv.Convert(false, typeof(Color), "44FF88|888888", CultureInfo.InvariantCulture);
        Assert.Equal(Color.FromRgb(0x88, 0x88, 0x88), result);
    }

    [Fact]
    public void No_Parameter_Uses_Default_Colors()
    {
        // Sin parámetro — no debe lanzar excepción
        var result = _conv.Convert(true, typeof(Color), null!, CultureInfo.InvariantCulture);
        Assert.IsType<Color>(result);
    }
}

public class BoolToTextConverterTests
{
    private readonly BoolToTextConverter _conv = new();

    [Fact]
    public void True_Returns_First_Text()
        => Assert.Equal("Activo", _conv.Convert(true, typeof(string), "Activo|Inactivo", CultureInfo.InvariantCulture));

    [Fact]
    public void False_Returns_Second_Text()
        => Assert.Equal("Inactivo", _conv.Convert(false, typeof(string), "Activo|Inactivo", CultureInfo.InvariantCulture));

    [Fact]
    public void No_Parameter_Uses_Default_Si_No()
    {
        Assert.Equal("Sí", _conv.Convert(true,  typeof(string), null!, CultureInfo.InvariantCulture));
        Assert.Equal("No", _conv.Convert(false, typeof(string), null!, CultureInfo.InvariantCulture));
    }
}

public class StringToColorConverterTests
{
    private readonly StringToColorConverter _conv = new();

    [Theory]
    [InlineData("#44FF88", 0x44, 0xFF, 0x88)]
    [InlineData("#FF4444", 0xFF, 0x44, 0x44)]
    [InlineData("#888888", 0x88, 0x88, 0x88)]
    [InlineData("#44AAFF", 0x44, 0xAA, 0xFF)]
    public void Valid_Hex_Returns_Correct_Color(string hex, byte r, byte g, byte b)
    {
        var result = (Color)_conv.Convert(hex, typeof(Color), null!, CultureInfo.InvariantCulture);
        Assert.Equal(Color.FromRgb(r, g, b), result);
    }

    [Fact]
    public void Null_Returns_Fallback_Gray()
    {
        var result = (Color)_conv.Convert(null, typeof(Color), null!, CultureInfo.InvariantCulture);
        Assert.Equal(Color.FromRgb(0x88, 0x88, 0x88), result);
    }

    [Fact]
    public void Empty_String_Returns_Fallback_Gray()
    {
        var result = (Color)_conv.Convert("", typeof(Color), null!, CultureInfo.InvariantCulture);
        Assert.Equal(Color.FromRgb(0x88, 0x88, 0x88), result);
    }

    [Fact]
    public void Invalid_Hex_Returns_Fallback_Gray()
    {
        var result = (Color)_conv.Convert("not-a-color", typeof(Color), null!, CultureInfo.InvariantCulture);
        Assert.Equal(Color.FromRgb(0x88, 0x88, 0x88), result);
    }

    [Fact]
    public void ConvertBack_Throws()
        => Assert.Throws<NotSupportedException>(() =>
            _conv.ConvertBack(Colors.Red, typeof(string), null!, CultureInfo.InvariantCulture));
}

public class NullToBoolConverterTests
{
    private readonly NullToBoolConverter _conv = new();

    [Fact]
    public void Non_Null_Returns_True()
        => Assert.Equal(true, _conv.Convert("value", typeof(bool), null!, CultureInfo.InvariantCulture));

    [Fact]
    public void Null_Returns_False()
        => Assert.Equal(false, _conv.Convert(null, typeof(bool), null!, CultureInfo.InvariantCulture));

    [Fact]
    public void Object_Returns_True()
        => Assert.Equal(true, _conv.Convert(new object(), typeof(bool), null!, CultureInfo.InvariantCulture));
}

public class LevelToColorConverterTests
{
    private readonly LevelToColorConverter _conv = new();

    [Theory]
    [InlineData(LogLevel.Debug,   0x88, 0x88, 0x88)]
    [InlineData(LogLevel.Info,    0xE8, 0xE8, 0xEE)]
    [InlineData(LogLevel.Warning, 0xFF, 0xCC, 0x44)]
    [InlineData(LogLevel.Error,   0xFF, 0x44, 0x44)]
    public void Level_Returns_Expected_Color(LogLevel level, byte r, byte g, byte b)
    {
        var brush = (SolidColorBrush)_conv.Convert(level, typeof(SolidColorBrush), null!, CultureInfo.InvariantCulture);
        Assert.Equal(Color.FromRgb(r, g, b), brush.Color);
    }

    [Fact]
    public void Unknown_Value_Returns_Default_Color()
    {
        var brush = (SolidColorBrush)_conv.Convert("not_a_level", typeof(SolidColorBrush), null!, CultureInfo.InvariantCulture);
        Assert.Equal(Color.FromRgb(0xE8, 0xE8, 0xEE), brush.Color);
    }
}
