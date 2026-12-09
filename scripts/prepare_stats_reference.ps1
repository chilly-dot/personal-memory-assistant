$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Drawing
$assetRoot = Join-Path (Split-Path $PSScriptRoot -Parent) 'frontend/assets/stats-reference'
New-Item -ItemType Directory -Force -Path $assetRoot | Out-Null
$sourcePath = 'C:/Users/HP/Desktop/图案6/可爱渐变风格办公图标合集.png'
$source = [Drawing.Image]::FromFile($sourcePath)
$sourceHash = (Get-FileHash -LiteralPath $sourcePath).Hash
$specs = @(
  @{Name='heading-bars.png';Rect=@(390,65,210,210);Size=@(84,84)},
  @{Name='header-cat.png';Rect=@(695,0,785,325);Size=@(471,195)},
  @{Name='folder-icon.png';Rect=@(90,335,195,180);Size=@(78,72)},
  @{Name='folder-art.png';Rect=@(320,327,250,212);Size=@(150,127)},
  @{Name='clock-icon.png';Rect=@(610,335,190,190);Size=@(76,76)},
  @{Name='bubble-art.png';Rect=@(835,338,230,205);Size=@(138,123)},
  @{Name='paperclip-icon.png';Rect=@(1105,335,192,190);Size=@(77,76)},
  @{Name='documents-art.png';Rect=@(1340,330,240,215);Size=@(144,129)},
  @{Name='check-icon.png';Rect=@(1620,340,180,175);Size=@(72,70)},
  @{Name='clipboard-art.png';Rect=@(1835,310,260,245);Size=@(156,147)},
  @{Name='trend-icon.png';Rect=@(100,555,180,150);Size=@(72,60)},
  @{Name='category-icon.png';Rect=@(370,560,155,140);Size=@(62,56)},
  @{Name='fire-icon.png';Rect=@(610,550,160,155);Size=@(64,62)}
)
try {
  $manifest = foreach ($spec in $specs) {
    $target = [Drawing.Bitmap]::new($spec.Size[0],$spec.Size[1])
    $g = [Drawing.Graphics]::FromImage($target)
    try {
      $g.InterpolationMode = [Drawing.Drawing2D.InterpolationMode]::HighQualityBicubic
      $g.DrawImage($source,[Drawing.Rectangle]::new(0,0,$target.Width,$target.Height),$spec.Rect[0],$spec.Rect[1],$spec.Rect[2],$spec.Rect[3],[Drawing.GraphicsUnit]::Pixel)
      $target.Save((Join-Path $assetRoot $spec.Name),[Drawing.Imaging.ImageFormat]::Png)
      @{source='可爱渐变风格办公图标合集.png';sha256=$sourceHash;output=$spec.Name;crop=$spec.Rect;size=$spec.Size}
    } finally {$g.Dispose();$target.Dispose()}
  }
  $manifest | ConvertTo-Json -Depth 4 | Set-Content (Join-Path $assetRoot 'sources.json') -Encoding utf8
} finally {$source.Dispose()}
