param(
    [Parameter(Mandatory=$true)][string]$JavaHome,
    [Parameter(Mandatory=$true)][string]$AndroidSdk,
    [Parameter(Mandatory=$true)][string]$Gradle
)
$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent $PSScriptRoot
$env:JAVA_HOME = (Resolve-Path -LiteralPath $JavaHome).Path
$env:ANDROID_HOME = (Resolve-Path -LiteralPath $AndroidSdk).Path
$env:GRADLE_USER_HOME = Join-Path $projectRoot 'build/android-tools/gradle-home'
$env:ANDROID_USER_HOME = Join-Path $projectRoot 'build/android-tools/user'
if (!(Test-Path -LiteralPath (Join-Path $env:JAVA_HOME 'bin/javac.exe'))) { throw '需要完整 JDK 17，不能使用仅 JRE 的目录' }
& $Gradle -p (Join-Path $projectRoot 'mobile/android') :app:assembleDebug :app:testDebugUnitTest --no-daemon --console=plain
if ($LASTEXITCODE -ne 0) { throw "Android build failed: $LASTEXITCODE" }
Get-FileHash -LiteralPath (Join-Path $projectRoot 'mobile/android/app/build/outputs/apk/debug/app-debug.apk') -Algorithm SHA256
