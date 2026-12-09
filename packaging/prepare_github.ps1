param([string]$Output = "dist\github-ready\personal-memory")

$ErrorActionPreference = 'Stop'
$root = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
Set-Location $root
$target = [IO.Path]::GetFullPath((Join-Path $root $Output))
$safeRoot = [IO.Path]::GetFullPath((Join-Path $root 'dist\github-ready'))
if (-not $target.StartsWith($safeRoot + [IO.Path]::DirectorySeparatorChar, [StringComparison]::OrdinalIgnoreCase)) {
    throw "输出必须位于 $safeRoot 内"
}
if (Test-Path -LiteralPath $target) { Remove-Item -LiteralPath $target -Recurse -Force }
New-Item -ItemType Directory -Path $target | Out-Null

function Copy-Selected($relative) {
    $source = Join-Path $root $relative
    $dest = Join-Path $target $relative
    New-Item -ItemType Directory -Path (Split-Path $dest) -Force | Out-Null
    Copy-Item -LiteralPath $source -Destination $dest -Recurse -Force
}

@('README.md','.gitignore','backend\requirements.txt','backend\__init__.py',
  'frontend\index.html','frontend\app.js','frontend\styles.css','frontend\package.json',
  'docs\USER_GUIDE.md','docs\DEVELOPMENT.md','docs\RELEASE_REVIEW.md',
  'packaging\launcher.py','packaging\make_assets.py','packaging\build.ps1',
  'packaging\branding\app-source.png','packaging\verify_icons.py','packaging\audit_bundle.py',
  'packaging\repair_shortcuts.ps1',
  'packaging\make_rounded_icon.ps1',
  'packaging\test_shortcuts.ps1',
  'docs\OPERATIONS.md','docs\PROJECT_TECHNICAL_GUIDE.md','docs\PROJECT_PRESENTATION.md',
  'packaging\migrate_data.py','packaging\prepare_github.ps1',
  'packaging\requirements-build.txt','packaging\personal-memory.iss',
  'frontend\promo\THREEUI-LICENSE.txt','frontend\assets\vendor').ForEach({ Copy-Selected $_ })

foreach ($dir in @('backend\api','backend\events','backend\llm','backend\memory',
                    'backend\persistence','backend\tests','frontend\components','frontend\assets')) {
    $src = Join-Path $root $dir
    $dst = Join-Path $target $dir
    New-Item -ItemType Directory -Path $dst -Force | Out-Null
    Get-ChildItem -LiteralPath $src -File | Where-Object { $_.Extension -in @('.py','.js','.png','.svg','.mjs') } |
        Copy-Item -Destination $dst
}
Get-ChildItem -LiteralPath (Join-Path $root 'backend') -File -Filter '*.py' |
    Copy-Item -Destination (Join-Path $target 'backend')
New-Item -ItemType Directory -Path (Join-Path $target 'backend\data') -Force | Out-Null
New-Item -ItemType File -Path (Join-Path $target 'backend\data\.gitkeep') -Force | Out-Null
New-Item -ItemType Directory -Path (Join-Path $target 'frontend\promo') -Force | Out-Null

# 只交付可重新生成的源码和公开授权文件；歌曲、成片及旧的私人演示素材不进入 GitHub 预览包。
$files = Get-ChildItem -LiteralPath $target -Recurse -File
if ($files | Where-Object { $_.Extension -in @('.mp3','.mp4','.wav','.webm') }) {
    throw 'GitHub 预览包中混入了媒体文件'
}
if (Test-Path -LiteralPath (Join-Path $target 'backend\data\settings.json')) {
    throw 'GitHub 预览包中混入了用户配置'
}
$root = $target.TrimEnd('\')
$manifest = $files | Sort-Object FullName | ForEach-Object {
    $relative = $_.FullName.Substring($root.Length).Replace('\',"/").TrimStart("/")
    # PS5.1 兼容：不用 [IO.Path]::GetRelativePath
    $hash = (Get-FileHash -LiteralPath $_.FullName -Algorithm SHA256).Hash.ToLowerInvariant()
    "$hash  $relative"
}
$manifest | Set-Content -LiteralPath (Join-Path $target 'SHA256SUMS.txt') -Encoding utf8
Write-Host "GitHub 预览目录：$target"
Write-Host "文件数：$($files.Count)；已排除真实数据、音乐和视频"
