param(
    [Parameter(Mandatory=$true)][string]$Browser,
    [string]$Session = 'system-eval-edge',
    [string]$Output = 'build/system-evaluation/ui'
)
$ErrorActionPreference = 'Stop'
New-Item -ItemType Directory -Force -Path $Output | Out-Null
$rows = @()
$views = @('对话','记忆库','待办事项','统计','AI 热点','导入','求职工作台','Skill 管理','学术PPT','设置','帮助')
foreach ($view in $views) {
    $watch = [Diagnostics.Stopwatch]::StartNew()
    & $Browser --session $Session find role button click --name $view --exact | Out-Null
    if ($LASTEXITCODE -ne 0) { throw "Navigation failed: $view" }
    & $Browser --session $Session wait 600 | Out-Null
    $script = '({headings:[...document.querySelectorAll("h1,h2,h3")].filter(e=>e.getBoundingClientRect().width).map(e=>e.textContent.trim()),overflow:document.documentElement.scrollWidth>innerWidth,brokenImages:[...document.images].filter(e=>e.complete&&e.naturalWidth===0).length,viewport:{width:innerWidth,height:innerHeight},visibleText:document.body.innerText.slice(0,12000)})'
    $raw = & $Browser --session $Session eval $script --json
    if ($LASTEXITCODE -ne 0) { throw "Page inspection failed: $view" }
    $data = ($raw | ConvertFrom-Json).data.result
    $watch.Stop()
    $rows += [pscustomobject]@{view=$view;details=$data;automation_step_ms=$watch.Elapsed.TotalMilliseconds}
    & $Browser --session $Session screenshot (Join-Path $Output ($view.Replace(' ','-')+'.png')) | Out-Null
    & $Browser --session $Session snapshot -i | Set-Content -Encoding utf8 (Join-Path $Output ($view.Replace(' ','-')+'.txt'))
}
& $Browser --session $Session errors --json | Set-Content -Encoding utf8 (Join-Path $Output 'browser-errors.json')
$report = [pscustomobject]@{scope='Owned Edge session, isolated server/account; 11 desktop navigation smoke samples, includes 600ms settling and CLI overhead; not application latency or full UI coverage';views=$rows}
$report | ConvertTo-Json -Depth 12 | Set-Content -Encoding utf8 (Join-Path $Output 'results.json')
Write-Output ('Captured '+$rows.Count+' views')
