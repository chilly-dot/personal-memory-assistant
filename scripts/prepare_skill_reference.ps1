$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Drawing
$repoRoot = Split-Path $PSScriptRoot -Parent
$assetRoot = Join-Path $repoRoot 'frontend/assets/skill-reference'
New-Item -ItemType Directory -Force -Path $assetRoot | Out-Null
$specs = @(
  @{ Source='ChatGPT 图像 2026年12月6日 11_52_45-1.png'; Output='chef-cat.png'; Rect=@(50,55,1350,1000); Size=@(405,300) },
  @{ Source='ChatGPT 图像 2026年12月6日 11_52_46-2.png'; Output='box-cat.png'; Rect=@(130,180,1160,780); Size=@(348,234) },
  @{ Source='ChatGPT 图像 2026年12月6日 11_52_47-4.png'; Output='folder.png'; Rect=@(180,280,870,720); Size=@(87,72) }
)
$manifest = foreach ($spec in $specs) {
  $sourcePath = Join-Path 'C:/Users/HP/Desktop/图案3' $spec.Source
  $source = [System.Drawing.Image]::FromFile($sourcePath)
  $target = [System.Drawing.Bitmap]::new($spec.Size[0],$spec.Size[1])
  $graphics = [System.Drawing.Graphics]::FromImage($target)
  try {
    $graphics.InterpolationMode = [System.Drawing.Drawing2D.InterpolationMode]::HighQualityBicubic
    $rect = [System.Drawing.Rectangle]::new(0,0,$target.Width,$target.Height)
    $graphics.DrawImage($source,$rect,$spec.Rect[0],$spec.Rect[1],$spec.Rect[2],$spec.Rect[3],[System.Drawing.GraphicsUnit]::Pixel)
    $target.Save((Join-Path $assetRoot $spec.Output),[System.Drawing.Imaging.ImageFormat]::Png)
    @{ source=$spec.Source; sha256=(Get-FileHash -LiteralPath $sourcePath -Algorithm SHA256).Hash; output=$spec.Output; crop=$spec.Rect; size=$spec.Size }
  } finally { $graphics.Dispose(); $target.Dispose(); $source.Dispose() }
}
$manifest | ConvertTo-Json -Depth 4 | Set-Content (Join-Path $assetRoot 'sources.json') -Encoding utf8
