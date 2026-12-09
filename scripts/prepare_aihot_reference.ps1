$ErrorActionPreference='Stop'
Add-Type -AssemblyName System.Drawing
$hotSource='C:/Users/HP/Desktop/图案7'
$hotTarget=Join-Path (Split-Path $PSScriptRoot -Parent) 'frontend/assets/aihot-reference'
New-Item -ItemType Directory -Force -Path $hotTarget | Out-Null
$hotSpecs=@(@{name='flame.png';file='ChatGPT 图像 2026年12月6日 17_08_09-1.png';rect=@(280,250,660,730);size=@(106,117)},@{name='header-cat.png';file='ChatGPT 图像 2026年12月6日 17_08_10-2.png';rect=@(0,0,2172,724);size=@(1086,362)})
$hotManifest=foreach($hotSpec in $hotSpecs){
 $hotPath=Join-Path $hotSource $hotSpec.file
 $hotImage=[Drawing.Image]::FromFile($hotPath)
 $hotBitmap=[Drawing.Bitmap]::new($hotSpec.size[0],$hotSpec.size[1])
 $hotGraphics=[Drawing.Graphics]::FromImage($hotBitmap)
 try{
  $hotGraphics.InterpolationMode=[Drawing.Drawing2D.InterpolationMode]::HighQualityBicubic
  $hotGraphics.DrawImage($hotImage,[Drawing.Rectangle]::new(0,0,$hotSpec.size[0],$hotSpec.size[1]),$hotSpec.rect[0],$hotSpec.rect[1],$hotSpec.rect[2],$hotSpec.rect[3],[Drawing.GraphicsUnit]::Pixel)
  $hotBitmap.Save((Join-Path $hotTarget $hotSpec.name),[Drawing.Imaging.ImageFormat]::Png)
  @{source=$hotSpec.file;sha256=(Get-FileHash -LiteralPath $hotPath).Hash;output=$hotSpec.name;crop=$hotSpec.rect;size=$hotSpec.size}
 }finally{$hotGraphics.Dispose();$hotBitmap.Dispose();$hotImage.Dispose()}
}
$hotManifest|ConvertTo-Json -Depth 4|Set-Content (Join-Path $hotTarget 'sources.json') -Encoding utf8
