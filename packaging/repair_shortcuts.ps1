param(
    [Parameter(Mandatory=$true)][string]$AppDirectory,
    [Parameter(Mandatory=$true)][string]$IconName,
    [string[]]$ShortcutDirectories
)

$ErrorActionPreference = 'Stop'
$appPath = (Resolve-Path -LiteralPath $AppDirectory).Path
$executable = Join-Path $appPath 'PersonalMemory.exe'
if (-not (Test-Path -LiteralPath $executable -PathType Leaf)) { throw 'Application executable not found' }
if ([IO.Path]::GetFileName($IconName) -ne $IconName -or [IO.Path]::GetExtension($IconName) -ne '.ico') {
    throw 'IconName must be an ICO filename inside the application directory'
}
$iconPath = Join-Path $appPath $IconName
if (-not (Test-Path -LiteralPath $iconPath -PathType Leaf)) { throw 'Application icon not found' }
if (-not $ShortcutDirectories) {
    $ShortcutDirectories = @(
        [Environment]::GetFolderPath('Desktop'),
        [Environment]::GetFolderPath('CommonDesktopDirectory'),
        (Join-Path ([Environment]::GetFolderPath('Programs')) '个人记忆助手'),
        [Environment]::GetFolderPath('Programs'),
        (Join-Path $env:APPDATA 'Microsoft\Internet Explorer\Quick Launch\User Pinned\TaskBar')
    )
}
if (-not ('PersonalMemoryShellNotify' -as [type])) {
    Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
public static class PersonalMemoryShellNotify {
    [DllImport("shell32.dll", CharSet = CharSet.Unicode)]
    public static extern void SHChangeNotify(uint eventId, uint flags, string item1, IntPtr item2);
}
'@
}
$shell = New-Object -ComObject WScript.Shell
$updated = @()
$failed = @()
foreach ($directory in ($ShortcutDirectories | Select-Object -Unique)) {
    if (-not $directory -or -not (Test-Path -LiteralPath $directory -PathType Container)) { continue }
    foreach ($file in (Get-ChildItem -LiteralPath $directory -Filter '*.lnk' -File)) {
        try {
            $shortcut = $shell.CreateShortcut($file.FullName)
            # Only links targeting this install are ours; keep names, args and working directory.
            if (-not [string]::Equals($shortcut.TargetPath, $executable, [StringComparison]::OrdinalIgnoreCase)) { continue }
            $shortcut.IconLocation = $iconPath + ',0'
            $shortcut.Save()
            # SHCNE_UPDATEITEM + SHCNF_PATHW: invalidate just this shortcut, without restarting Explorer.
            [PersonalMemoryShellNotify]::SHChangeNotify(0x2000, 0x1005, $file.FullName, [IntPtr]::Zero)
            $updated += $file.FullName
        } catch {
            $failed += @{shortcut=$file.FullName;error=$_.Exception.Message}
        }
    }
}
@{updated=$updated;failed=$failed;icon=$iconPath} | ConvertTo-Json -Depth 3
if ($failed.Count) { exit 1 }
