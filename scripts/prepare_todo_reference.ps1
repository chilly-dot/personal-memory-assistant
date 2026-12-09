$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Drawing
$repoRoot = Split-Path $PSScriptRoot -Parent
$assetRoot = Join-Path $repoRoot 'frontend/assets/todo-reference'
New-Item -ItemType Directory -Force -Path $assetRoot | Out-Null
$specs = @(
  @{Source='ChatGPT 图像 2026年12月6日 14_35_43-3.png';Output='header-cat.png';Rect=@(65,90,1320,850);Size=@(396,255)},
  @{Source='ChatGPT 图像 2026年12月6日 14_35_44-4.png';Output='checklist-cat.png';Rect=@(85,140,1260,800);Size=@(504,320)},
  @{Source='ChatGPT 图像 2026年12月6日 14_35_42-2.png';Output='resting-cat.png';Rect=@(170,70,1160,900);Size=@(348,270)}
)
$manifest = foreach ($spec in $specs) {
  $path = Join-Path 'C:/Users/HP/Desktop/图案5' $spec.Source
  $source = [Drawing.Image]::FromFile($path)
  $target = [Drawing.Bitmap]::new($spec.Size[0],$spec.Size[1])
  $g = [Drawing.Graphics]::FromImage($target)
  try {
    $g.InterpolationMode = [Drawing.Drawing2D.InterpolationMode]::HighQualityBicubic
    $g.DrawImage($source,[Drawing.Rectangle]::new(0,0,$target.Width,$target.Height),$spec.Rect[0],$spec.Rect[1],$spec.Rect[2],$spec.Rect[3],[Drawing.GraphicsUnit]::Pixel)
    $target.Save((Join-Path $assetRoot $spec.Output),[Drawing.Imaging.ImageFormat]::Png)
    @{source=$spec.Source;sha256=(Get-FileHash -LiteralPath $path).Hash;output=$spec.Output;crop=$spec.Rect;size=$spec.Size}
  } finally { $g.Dispose();$target.Dispose();$source.Dispose() }
}
$manifest | ConvertTo-Json -Depth 4 | Set-Content (Join-Path $assetRoot 'sources.json') -Encoding utf8
