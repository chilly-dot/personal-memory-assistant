$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Drawing
$repoRoot = Split-Path $PSScriptRoot -Parent
$assetRoot = Join-Path $repoRoot 'frontend/assets/library-reference'
New-Item -ItemType Directory -Force -Path $assetRoot | Out-Null
$specs = @(
  @{Source='ChatGPT 图像 2026年12月6日 14_23_19-1.png';Output='reading-cat.png';Rect=@(165,160,1120,800);Size=@(336,240)},
  @{Source='ChatGPT 图像 2026年12月6日 14_23_20-2.png';Output='memory-box.png';Rect=@(120,190,1200,730);Size=@(480,292)},
  @{Source='ChatGPT 图像 2026年12月6日 14_23_21-3.png';Output='sleeping-books.png';Rect=@(170,120,1140,800);Size=@(342,240)}
)
$manifest = foreach ($spec in $specs) {
  $path = Join-Path 'C:/Users/HP/Desktop/图案4' $spec.Source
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
