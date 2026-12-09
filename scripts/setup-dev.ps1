param([string]$Python = 'python', [switch]$SkipInstall, [switch]$LocalSemantic)
$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent $PSScriptRoot
Push-Location $projectRoot
try {
    $venvPython = Join-Path $projectRoot '.venv/Scripts/python.exe'
    if (-not (Test-Path -LiteralPath $venvPython)) {
        & $Python -c "import sys; sys.exit(0 if sys.version_info >= (3,11) else '需要 Python 3.11+；请用 -Python 指定解释器路径')"
        if ($LASTEXITCODE) { throw 'Python 版本检查失败' }
        & $Python -m venv .venv
        if ($LASTEXITCODE) { throw '虚拟环境创建失败' }
    }
    & $venvPython -c "import sys; sys.exit(0 if sys.version_info >= (3,11) else '已有虚拟环境需要 Python 3.11+')"
    if ($LASTEXITCODE) { throw '虚拟环境版本不兼容；请保留旧环境并另行准备兼容环境' }
    $npm = (Get-Command npm.cmd -ErrorAction Stop).Source
    if (-not $SkipInstall) {
        & $venvPython -m ensurepip
        if ($LASTEXITCODE) { throw 'pip 初始化失败' }
        & $venvPython -m pip install -r backend/requirements.txt
        if ($LASTEXITCODE) { throw '后端依赖安装失败' }
        foreach ($folder in @('resume-app', 'backend/pptgen/assets')) {
            & $npm ci --prefix $folder --no-audit --no-fund
            if ($LASTEXITCODE) { throw "依赖安装失败：$folder" }
        }
    }
    if ($LocalSemantic) {
        & $venvPython -m pip install -r backend/requirements-semantic.txt
        if ($LASTEXITCODE) { throw '本地模型运行依赖安装失败' }
        & $venvPython scripts/prepare_team_semantic.py
        if ($LASTEXITCODE) { throw '本地模型下载或校验失败；应用仍可使用关键词检索' }
    }
    & $npm run build --prefix resume-app
    if ($LASTEXITCODE) { throw '简历类型检查或构建失败' }
    $resumeTarget = Join-Path $projectRoot 'frontend/resume'
    New-Item -ItemType Directory -Path $resumeTarget -Force | Out-Null
    Copy-Item -Path (Join-Path $projectRoot 'resume-app/dist/*') -Destination $resumeTarget -Recurse -Force
    Write-Host '开发环境已准备完成。启动：.venv/Scripts/python.exe -m uvicorn backend.main:app --host 127.0.0.1 --port 8000'
} finally {
    Pop-Location
}
