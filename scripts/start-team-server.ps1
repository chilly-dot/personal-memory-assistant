param([string]$LanIp = '', [int]$Port = 8443, [string]$DataDirectory = '', [switch]$Check)
$ErrorActionPreference = 'Stop'
$projectDirectory = Split-Path -Parent $PSScriptRoot
$pythonExecutable = Join-Path $projectDirectory 'packaging/.venv/Scripts/python.exe'
if (-not (Test-Path -LiteralPath $pythonExecutable)) { throw '请先安装项目的 Python 依赖。' }
if (-not $LanIp) {
    $LanIp = Get-NetIPConfiguration | Where-Object { $_.IPv4DefaultGateway } | ForEach-Object { $_.IPv4Address.IPAddress } | Select-Object -First 1
}
if (-not $LanIp) { throw '未找到局域网地址，请通过 -LanIp 指定当前电脑的 IPv4 地址。' }
$arguments = @('-m', 'backend.team_server', '--lan-ip', $LanIp, '--port', "$Port")
if ($DataDirectory) { $arguments += @('--data-dir', $DataDirectory) }
if ($Check) { $arguments += '--check' }
Push-Location -LiteralPath $projectDirectory
try { & $pythonExecutable @arguments; if ($LASTEXITCODE) { if ($Check) { throw '团队服务检查未通过，请检查上面的提示。' }; throw '团队服务未能启动，请检查上面的提示。' } }
finally { Pop-Location }
