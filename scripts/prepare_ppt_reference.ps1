$ErrorActionPreference='Stop'
Add-Type -AssemblyName System.Drawing
$pptSource='C:/Users/HP/Desktop/图案9'
$pptTarget=Join-Path (Split-Path $PSScriptRoot -Parent) 'frontend/assets/ppt-academic'
New-Item -ItemType Directory -Force -Path $pptTarget | Out-Null
$pptSpecs=@(
 @{name='cap.png';file='12_25_54-1';rect=@(110,115,1030,1035);size=@(112,113)},
 @{name='document.png';file='12_26_00-2';rect=@(115,115,1010,1015);size=@(78,78)},
 @{name='scholar-cat.png';file='12_26_04-3';rect=@(0,155,1448,845);size=@(580,338)},
 @{name='history-empty.png';file='12_26_09-4';rect=@(120,150,1200,850);size=@(360,255)}
)
$pptManifest=foreach($pptSpec in $pptSpecs){
 $pptFile=Get-ChildItem -LiteralPath $pptSource -File | Where-Object Name -Like "*$($pptSpec.file).png" | Select-Object -First 1
 $pptImage=[Drawing.Image]::FromFile($pptFile.FullName);$pptBitmap=[Drawing.Bitmap]::new($pptSpec.size[0],$pptSpec.size[1]);$pptGraphics=[Drawing.Graphics]::FromImage($pptBitmap)
 try{$pptGraphics.InterpolationMode=[Drawing.Drawing2D.InterpolationMode]::HighQualityBicubic;$pptGraphics.DrawImage($pptImage,[Drawing.Rectangle]::new(0,0,$pptSpec.size[0],$pptSpec.size[1]),$pptSpec.rect[0],$pptSpec.rect[1],$pptSpec.rect[2],$pptSpec.rect[3],[Drawing.GraphicsUnit]::Pixel);$pptBitmap.Save((Join-Path $pptTarget $pptSpec.name),[Drawing.Imaging.ImageFormat]::Png);@{source=$pptFile.Name;sha256=(Get-FileHash -LiteralPath $pptFile.FullName).Hash;output=$pptSpec.name;crop=$pptSpec.rect;size=$pptSpec.size}}
 finally{$pptGraphics.Dispose();$pptBitmap.Dispose();$pptImage.Dispose()}
}
$pptManifest|ConvertTo-Json -Depth 4|Set-Content (Join-Path $pptTarget 'sources.json') -Encoding utf8
