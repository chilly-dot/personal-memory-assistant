$ErrorActionPreference='Stop'
Add-Type -AssemblyName System.Drawing
$careerSource='C:/Users/HP/Desktop/图案8'
$careerTarget=Join-Path (Split-Path $PSScriptRoot -Parent) 'frontend/assets/career-reference'
New-Item -ItemType Directory -Force -Path $careerTarget | Out-Null
$careerSpecs=@(
 @{n='briefcase';f='21_26_22-1';r=@(170,200,910,840);w=112;h=104},
 @{n='header-cat';f='21_26_25-2';r=@(65,210,1310,680);w=524;h=272},
 @{n='welcome-cat';f='21_26_27-3';r=@(125,215,1210,680);w=605;h=340},
 @{n='reminder';f='21_26_39-8';r=@(330,350,600,550);w=96;h=88}
)
foreach($careerAtlas in @(@{f='21_26_32-5';names=@('nav-send','nav-resume','nav-interview','nav-target')},@{f='21_26_34-6';names=@('metric-send','metric-calendar','metric-star','metric-check')},@{f='21_26_36-7';names=@('quick-resume','quick-skills','quick-target','quick-interview')})){
 for($careerI=0;$careerI -lt 4;$careerI++){ $careerSpecs+=@{n=$careerAtlas.names[$careerI];f=$careerAtlas.f;r=@(($careerI*543),80,543,560);w=96;h=99} }
}
$careerManifest=foreach($careerSpec in $careerSpecs){
 $careerFile=Get-ChildItem -LiteralPath $careerSource -File | Where-Object Name -Like "*$($careerSpec.f).png" | Select-Object -First 1
 $careerImage=[Drawing.Image]::FromFile($careerFile.FullName)
 $careerBitmap=[Drawing.Bitmap]::new($careerSpec.w,$careerSpec.h)
 $careerGraphics=[Drawing.Graphics]::FromImage($careerBitmap)
 try{
  $careerGraphics.InterpolationMode=[Drawing.Drawing2D.InterpolationMode]::HighQualityBicubic
  $careerGraphics.DrawImage($careerImage,[Drawing.Rectangle]::new(0,0,$careerSpec.w,$careerSpec.h),$careerSpec.r[0],$careerSpec.r[1],$careerSpec.r[2],$careerSpec.r[3],[Drawing.GraphicsUnit]::Pixel)
  $careerBitmap.Save((Join-Path $careerTarget ($careerSpec.n+'.png')),[Drawing.Imaging.ImageFormat]::Png)
  @{source=$careerFile.Name;sha256=(Get-FileHash -LiteralPath $careerFile.FullName).Hash;output=$careerSpec.n+'.png';crop=$careerSpec.r;size=@($careerSpec.w,$careerSpec.h)}
 }finally{$careerGraphics.Dispose();$careerBitmap.Dispose();$careerImage.Dispose()}
}
$careerManifest | ConvertTo-Json -Depth 5 | Set-Content (Join-Path $careerTarget 'sources.json') -Encoding utf8
