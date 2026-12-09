param(
    [Parameter(Mandatory=$true)][string]$Source,
    [Parameter(Mandatory=$true)][string]$Output
)
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Drawing
$sourceImage = [Drawing.Image]::FromFile((Resolve-Path -LiteralPath $Source).Path)
$canvas = New-Object Drawing.Bitmap(1024,1024,[Drawing.Imaging.PixelFormat]::Format32bppArgb)
$graphics = [Drawing.Graphics]::FromImage($canvas)
$outline = New-Object Drawing.Drawing2D.GraphicsPath
try {
    $graphics.Clear([Drawing.Color]::Transparent)
    $graphics.InterpolationMode = [Drawing.Drawing2D.InterpolationMode]::HighQualityBicubic
    $graphics.PixelOffsetMode = [Drawing.Drawing2D.PixelOffsetMode]::HighQuality
    $graphics.SmoothingMode = [Drawing.Drawing2D.SmoothingMode]::AntiAlias
    # The supplied 1254px artwork has a rounded badge surrounded by white canvas.
    # Export the badge at its original aspect ratio, with an alpha silhouette.
    $sourceRect = New-Object Drawing.RectangleF(92,95,1071,1053)
    $destination = New-Object Drawing.RectangleF(24,32,976,960)
    $radius = 190.0
    $diameter = 2 * $radius
    $outline.AddArc($destination.X,$destination.Y,$diameter,$diameter,180,90)
    $outline.AddArc($destination.Right-$diameter,$destination.Y,$diameter,$diameter,270,90)
    $outline.AddArc($destination.Right-$diameter,$destination.Bottom-$diameter,$diameter,$diameter,0,90)
    $outline.AddArc($destination.X,$destination.Bottom-$diameter,$diameter,$diameter,90,90)
    $outline.CloseFigure()
    $graphics.SetClip($outline)
    $graphics.DrawImage($sourceImage,$destination,$sourceRect,[Drawing.GraphicsUnit]::Pixel)
    $canvas.Save([IO.Path]::GetFullPath($Output),[Drawing.Imaging.ImageFormat]::Png)
} finally {
    $outline.Dispose()
    $graphics.Dispose()
    $canvas.Dispose()
    $sourceImage.Dispose()
}
