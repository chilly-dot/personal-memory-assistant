param(
    [string]$Python = "packaging\.venv\Scripts\python.exe",
    [string]$InnoCompiler = "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe",
    [string]$LibreOffice = 'C:\Program Files\LibreOffice',
    [string]$Poppler = 'tools\poppler-24.08.0',
    [switch]$UseExistingQualityGate,
    [switch]$SkipDependencyInstall
)

$ErrorActionPreference = 'Stop'
$root = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
Set-Location $root

if (-not (Test-Path -LiteralPath $Python)) {
    python -m venv packaging\.venv
    if ($LASTEXITCODE -ne 0) { throw "创建打包环境失败：$Python" }
}
if (-not (Test-Path -LiteralPath $InnoCompiler)) { throw "找不到 Inno Setup 编译器：$InnoCompiler" }

if (-not $SkipDependencyInstall) {
    & $Python -m pip install -q -r backend\requirements.txt -r packaging\requirements-build.txt
    if ($LASTEXITCODE -ne 0) { throw '依赖安装失败' }
} else {
    & $Python -m pip check
    if ($LASTEXITCODE -ne 0) { throw '现有依赖不一致，不能跳过安装' }
}
$appVersion = & $Python -c "from backend.version import VERSION; print(VERSION)"
if ($LASTEXITCODE -ne 0 -or -not ($appVersion -match '^\d+\.\d+\.\d+$')) { throw '无法读取应用版本' }
& $Python packaging\make_assets.py
if ($LASTEXITCODE -ne 0) { throw '安装界面素材生成失败' }
& powershell.exe -NoProfile -NonInteractive -ExecutionPolicy Bypass -File packaging\test_shortcuts.ps1
if ($LASTEXITCODE -ne 0) { throw '快捷方式图标修复检查失败' }
if ($UseExistingQualityGate) { & $Python scripts\quality_gate.py --verify-existing }
else { & $Python scripts\quality_gate.py }
if ($LASTEXITCODE -ne 0) { throw '发布门禁失败：查看 build\quality\gate.json 与各检查日志' }

Push-Location resume-app
try {
    & npm.cmd run build
    if ($LASTEXITCODE -ne 0) { throw '简历子应用构建失败' }
} finally { Pop-Location }
Copy-Item resume-app\dist\* frontend\resume -Recurse -Force

$runtimeFrontend = Join-Path $root 'build\runtime-frontend'
if (Test-Path -LiteralPath $runtimeFrontend) {
    $resolved = (Resolve-Path -LiteralPath $runtimeFrontend).Path
    if (-not $resolved.StartsWith((Join-Path $root 'build') + '\', [StringComparison]::OrdinalIgnoreCase)) {
        throw "拒绝清理工作区外目录：$resolved"
    }
    Remove-Item -LiteralPath $resolved -Recurse -Force
}
New-Item -ItemType Directory -Path $runtimeFrontend -Force | Out-Null
# Stage only program resources. Never include backend/data, account records,
# settings, uploads, local backups, test fixtures or development media.
$runtimeTools = Join-Path $root 'build\runtime-tools'
if (Test-Path -LiteralPath $runtimeTools) {
    $resolved = (Resolve-Path -LiteralPath $runtimeTools).Path
    if (-not $resolved.StartsWith((Join-Path $root 'build') + '\', [StringComparison]::OrdinalIgnoreCase)) { throw "拒绝清理：$resolved" }
    Remove-Item -LiteralPath $resolved -Recurse -Force
}
New-Item -ItemType Directory -Path (Join-Path $runtimeTools 'node'),(Join-Path $runtimeTools 'LibreOffice') -Force | Out-Null
$nodeExecutable = (Get-Command node.exe -ErrorAction Stop).Source
Copy-Item -LiteralPath $nodeExecutable -Destination (Join-Path $runtimeTools 'node\node.exe')
foreach ($folder in @('program','share','presets','readmes')) {
    $source = Join-Path $LibreOffice $folder
    if (-not (Test-Path -LiteralPath $source)) { throw "缺少PPT渲染资源：$source" }
    Copy-Item -LiteralPath $source -Destination (Join-Path $runtimeTools 'LibreOffice') -Recurse
}
Copy-Item -LiteralPath $Poppler -Destination (Join-Path $runtimeTools 'poppler-24.08.0') -Recurse
& npm.cmd ci --prefix backend\pptgen\assets --omit=dev
if ($LASTEXITCODE -ne 0) { throw 'PPT渲染依赖安装失败' }

& $Python scripts/build_plugins.py --stage $runtimeFrontend
if ($LASTEXITCODE -ne 0) { throw '插件分包失败' }

# Pin Python's own OpenSSL pair. PDF tools can contain identically named DLLs
# with a different ABI; those must stay inside their own tool directories.
$tlsJson = & $Python -c "import json,sys; from pathlib import Path; roots=[Path(sys.base_prefix)/'Library'/'bin',Path(sys.base_prefix)/'DLLs',Path(sys.base_prefix)]; pairs=[(r/a,r/b) for r in roots for a,b in [('libssl-3-x64.dll','libcrypto-3-x64.dll'),('libssl-3.dll','libcrypto-3.dll')] if (r/a).is_file() and (r/b).is_file()]; assert pairs, 'Python OpenSSL DLLs not found'; print(json.dumps({'ssl':str(pairs[0][0]),'crypto':str(pairs[0][1])}))"
if ($LASTEXITCODE -ne 0) { throw '无法确定Python的TLS运行库' }
$tls = $tlsJson | ConvertFrom-Json
$tlsJson | Set-Content -LiteralPath (Join-Path $root 'build\python-tls.json') -Encoding utf8
& $Python packaging\write_version.py
if ($LASTEXITCODE -ne 0) { throw '程序版本资源生成失败' }

# Signed Microsoft bootstrapper installs the per-user WebView2 runtime if absent.
$webViewInstaller = Join-Path $root 'build\MicrosoftEdgeWebview2Setup.exe'
if (-not (Test-Path -LiteralPath $webViewInstaller)) {
    Invoke-WebRequest -Uri 'https://go.microsoft.com/fwlink/p/?LinkId=2124703' -OutFile $webViewInstaller -TimeoutSec 60
}
$webViewSignature = Get-AuthenticodeSignature -LiteralPath $webViewInstaller
if ($webViewSignature.Status -ne 'Valid' -or $webViewSignature.SignerCertificate.Subject -notmatch 'O=Microsoft Corporation') {
    throw 'WebView2安装器签名验证失败'
}

& $Python scripts\quality_gate.py --verify-existing
if ($LASTEXITCODE -ne 0) { throw '源码在检查后发生变化，停止打包并要求重新检查' }
$pluginExclusions = @(& $Python scripts/build_plugins.py --excludes)
if ($LASTEXITCODE -ne 0) { throw '插件排除列表生成失败' }
& $Python -m PyInstaller --noconfirm --clean --onedir --windowed `
    --name PersonalMemory `
    --contents-directory "pm-$appVersion-r24" `
    --icon packaging\assets\app.ico `
    --version-file packaging\assets\version-info.txt `
    --add-binary "$($tls.ssl);." `
    --add-binary "$($tls.crypto);." `
    --add-data "build\runtime-frontend;frontend" `
    --add-data "packaging\assets\app.png;packaging\assets" `
    --add-data "build\runtime-tools\node;tools/node" `
    --add-data "backend\plugin_catalog.json;backend" `
    --add-data "backend\builtin_tools;backend/builtin_tools" `
    @pluginExclusions `
    --collect-submodules docx `
    --collect-submodules pypdf `
    --collect-submodules openpyxl `
    --collect-submodules pyzipper `
    --collect-submodules Cryptodome `
    --collect-all webview `
    packaging\launcher.py
if ($LASTEXITCODE -ne 0) { throw '程序打包失败' }
& $Python packaging\audit_bundle.py
if ($LASTEXITCODE -ne 0) { throw '安装资源检查未通过，停止制作安装包' }

$smokeHome = Join-Path $env:TEMP ('personal-memory-packaged-smoke-' + [guid]::NewGuid().ToString('N'))
$smoke = Join-Path $smokeHome 'result.json'
$previousPluginPath = $env:PM_SMOKE_PLUGINS
$previousAppHome = $env:PM_APP_HOME
$previousDataDir = $env:PM_DATA_DIR
$previousSkillsDir = $env:PM_SKILLS_DIR
$previousLocalAppData = $env:LOCALAPPDATA
try {
    $env:PM_SMOKE_PLUGINS = Join-Path $root 'dist\plugins'
    $env:PM_APP_HOME = $smokeHome
    $env:PM_DATA_DIR = Join-Path $smokeHome 'data'
    $env:PM_SKILLS_DIR = Join-Path $smokeHome '.PsnMory\skills'
    $env:LOCALAPPDATA = $smokeHome
    $process = Start-Process -FilePath (Join-Path $root 'dist\PersonalMemory\PersonalMemory.exe') `
        -ArgumentList @('--smoke-result', $smoke) -Wait -PassThru -WindowStyle Hidden
    $desktopSmoke = Join-Path $smokeHome 'desktop-result.json'
    $desktopProcess = Start-Process -FilePath (Join-Path $root 'dist\PersonalMemory\PersonalMemory.exe') `
        -ArgumentList @('--desktop-smoke-result', $desktopSmoke) -Wait -PassThru -WindowStyle Hidden
} finally {
    $env:PM_SMOKE_PLUGINS = $previousPluginPath
    $env:PM_APP_HOME = $previousAppHome
    $env:PM_DATA_DIR = $previousDataDir
    $env:PM_SKILLS_DIR = $previousSkillsDir
    $env:LOCALAPPDATA = $previousLocalAppData
}
if ($process.ExitCode -ne 0 -or -not (Test-Path -LiteralPath $smoke)) { throw '安装版启动检查失败' }
$result = Get-Content -LiteralPath $smoke -Raw | ConvertFrom-Json
if (-not $result.ok) { throw "安装版健康检查失败：$($result.error)" }
if ($desktopProcess.ExitCode -ne 0 -or -not (Test-Path -LiteralPath $desktopSmoke)) { throw '原生窗口检查失败' }
$desktopResult = Get-Content -LiteralPath $desktopSmoke -Raw | ConvertFrom-Json
if (-not $desktopResult.ok) { throw "原生窗口检查失败：$($desktopResult.error)" }
Copy-Item -LiteralPath $smoke -Destination (Join-Path $root "build\packaged-smoke-$appVersion.json") -Force
Copy-Item -LiteralPath $desktopSmoke -Destination (Join-Path $root "build\desktop-smoke-$appVersion.json") -Force

& $InnoCompiler "/DAppVersion=$appVersion" packaging\personal-memory.iss
if ($LASTEXITCODE -ne 0) { throw '安装包编译失败' }
& $Python packaging\verify_icons.py
if ($LASTEXITCODE -ne 0) { throw '程序或安装包未嵌入新图标' }
$installerPath = Join-Path $root "dist\installer\PersonalMemory-Setup-$appVersion-R24-win64.exe"
$installerHash = (Get-FileHash -LiteralPath $installerPath -Algorithm SHA256).Hash
Set-Content -LiteralPath ($installerPath + '.sha256') -Value ($installerHash + "  PersonalMemory-Setup-$appVersion-R24-win64.exe") -Encoding ascii
Write-Host "安装包已生成：$root\dist\installer\PersonalMemory-Setup-$appVersion-R24-win64.exe"
