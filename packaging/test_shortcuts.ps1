$ErrorActionPreference = 'Stop'
$testRoot = Join-Path $env:TEMP ('pm-shortcut-test-' + [guid]::NewGuid().ToString('N'))
$app = Join-Path $testRoot 'app'
$links = Join-Path $testRoot 'links'
New-Item -ItemType Directory -Path $app,$links -Force | Out-Null
[IO.File]::WriteAllText((Join-Path $app 'PersonalMemory.exe'), 'test fixture; never executed')
Copy-Item -LiteralPath (Join-Path $PSScriptRoot 'assets/app.ico') -Destination (Join-Path $app 'test-cat.ico')
$shell = New-Object -ComObject WScript.Shell
$ours = Join-Path $links 'renamed-app.lnk'
$other = Join-Path $links 'another-app.lnk'
$shortcut = $shell.CreateShortcut($ours)
$shortcut.TargetPath = Join-Path $app 'PersonalMemory.exe'
$shortcut.Arguments = '--preserve-this-argument'
$shortcut.WorkingDirectory = $app
$shortcut.Description = 'preserve description'
$shortcut.Save()
$shortcut = $shell.CreateShortcut($other)
$shortcut.TargetPath = Join-Path $testRoot 'other.exe'
$shortcut.IconLocation = 'shell32.dll,0'
$shortcut.Save()
$otherBefore = (Get-FileHash -LiteralPath $other).Hash
& (Join-Path $PSScriptRoot 'repair_shortcuts.ps1') -AppDirectory $app -IconName 'test-cat.ico' -ShortcutDirectories @($links) | Out-Null
$shortcut = $shell.CreateShortcut($ours)
if ($shortcut.IconLocation -ne ((Join-Path $app 'test-cat.ico') + ',0') -or
    $shortcut.Arguments -ne '--preserve-this-argument' -or
    $shortcut.WorkingDirectory -ne $app -or $shortcut.Description -ne 'preserve description') {
    throw 'Repair changed shortcut metadata or did not set the cat icon'
}
if ((Get-FileHash -LiteralPath $other).Hash -ne $otherBefore) { throw 'Unrelated shortcut was changed' }
& (Join-Path $PSScriptRoot 'repair_shortcuts.ps1') -AppDirectory $app -IconName 'test-cat.ico' -ShortcutDirectories @($links) | Out-Null
$beforeInvalid = (Get-FileHash -LiteralPath $ours).Hash
$rejected = $false
try {
    & (Join-Path $PSScriptRoot 'repair_shortcuts.ps1') -AppDirectory $app -IconName '../outside.ico' -ShortcutDirectories @($links) | Out-Null
} catch { $rejected = $true }
if (-not $rejected -or (Get-FileHash -LiteralPath $ours).Hash -ne $beforeInvalid) { throw 'Invalid icon input was not rejected before writes' }
@{ok=$true;root=$testRoot;own_link_updated=$true;unrelated_link_unchanged=$true;metadata_preserved=$true;repeat_safe=$true;invalid_path_rejected=$true} | ConvertTo-Json
