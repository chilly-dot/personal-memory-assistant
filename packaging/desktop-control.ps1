param(
    [string]$AppHome = (Join-Path $env:LOCALAPPDATA 'PersonalMemory'),
    [Parameter(Mandatory=$true)][string]$AppExe,
    [switch]$AllowLegacy,
    [string]$LegacyWindowTitle = '个人记忆助手'
)
# Return a reason code, never a control token or raw response.
# No process killing: both paths let the old application's own loop exit.
$ErrorActionPreference = 'Stop'
try {
    # Windows PowerShell x86 cannot always read the path of an x64 process.
    if ([Environment]::Is64BitOperatingSystem -and -not [Environment]::Is64BitProcess) {
        $native = Join-Path $env:WINDIR 'Sysnative\WindowsPowerShell\v1.0\powershell.exe'
        $forward = @('-AppHome',$AppHome,'-AppExe',$AppExe,'-LegacyWindowTitle',$LegacyWindowTitle)
        if ($AllowLegacy) { $forward += '-AllowLegacy' }
        & $native -NoProfile -NonInteractive -ExecutionPolicy Bypass -File $PSCommandPath @forward
        exit $LASTEXITCODE
    }
    $recordPath = Join-Path $AppHome 'port.json'
    if (-not (Test-Path -LiteralPath $recordPath)) { exit 10 }
    $record = Get-Content -LiteralPath $recordPath -Raw -Encoding UTF8 | ConvertFrom-Json
    $expectedExe = [IO.Path]::GetFullPath($AppExe)
    if ($record.control_port -and $record.token -and $record.pid) {
        $oldProcess = Get-Process -Id ([int]$record.pid) -ErrorAction SilentlyContinue
        if (-not $oldProcess) { exit 0 }
        if (-not [string]::Equals($oldProcess.Path, $expectedExe, [StringComparison]::OrdinalIgnoreCase)) { exit 11 }
        $listener = @(Get-NetTCPConnection -State Listen -LocalAddress '127.0.0.1' -LocalPort ([int]$record.control_port) -ErrorAction SilentlyContinue)
        if ($listener.Count -ne 1 -or $listener[0].OwningProcess -ne $oldProcess.Id) { exit 12 }
        $uri = 'http://127.0.0.1:' + [int]$record.control_port + '/shutdown'
        $request = [Net.HttpWebRequest]::Create($uri)
        $request.Proxy = $null
        $request.AllowAutoRedirect = $false
        $request.Method = 'POST'
        $request.ContentLength = 0
        $request.Timeout = 280000
        $request.Headers.Add('X-PM-Desktop-Token', [string]$record.token)
        $response = $request.GetResponse()
        try {
            $reader = New-Object IO.StreamReader($response.GetResponseStream(), [Text.Encoding]::UTF8)
            try { $answer = $reader.ReadToEnd() | ConvertFrom-Json } finally { $reader.Dispose() }
        } finally { $response.Dispose() }
        if ($answer.ok -ne $true) {
            if ($answer.error -match '提醒|闹钟') { exit 13 }
            if ($answer.error -match '尚未就绪|已有退出请求') { exit 14 }
            exit 15
        }
    } elseif ($AllowLegacy) {
        # 1.0.14 and older expose only a backend port. Verify its owner and
        # executable before sending the same stop message pystray uses itself.
        $listener = @(Get-NetTCPConnection -State Listen -LocalAddress '127.0.0.1' -LocalPort ([int]$record.port) -ErrorAction SilentlyContinue)
        if ($listener.Count -ne 1) { exit 2 }
        $oldProcess = Get-Process -Id $listener[0].OwningProcess -ErrorAction Stop
        if (-not [string]::Equals($oldProcess.Path, $expectedExe, [StringComparison]::OrdinalIgnoreCase)) { exit 11 }
        Add-Type -TypeDefinition @'
using System;
using System.Text;
using System.Collections.Generic;
using System.Runtime.InteropServices;
public static class PMLegacyWindows {
  public delegate bool EnumProc(IntPtr hwnd, IntPtr data);
  [DllImport("user32.dll")] static extern bool EnumWindows(EnumProc callback, IntPtr data);
  [DllImport("user32.dll")] static extern uint GetWindowThreadProcessId(IntPtr hwnd, out uint pid);
  [DllImport("user32.dll", CharSet=CharSet.Unicode)] static extern int GetClassName(IntPtr hwnd, StringBuilder text, int length);
  [DllImport("user32.dll", CharSet=CharSet.Unicode)] static extern int GetWindowText(IntPtr hwnd, StringBuilder text, int length);
  [DllImport("user32.dll")] public static extern bool PostMessage(IntPtr hwnd, uint message, IntPtr w, IntPtr l);
  [DllImport("user32.dll")] public static extern bool IsWindow(IntPtr hwnd);
  public static IntPtr[] Find(uint owner, bool tray, string expectedTitle) {
    var found = new List<IntPtr>();
    EnumWindows((hwnd, data) => {
      uint pid; GetWindowThreadProcessId(hwnd, out pid);
      if (pid != owner) return true;
      var cls = new StringBuilder(256); GetClassName(hwnd, cls, cls.Capacity);
      var title = new StringBuilder(512); GetWindowText(hwnd, title, title.Capacity);
      if (tray ? cls.ToString().StartsWith("personal-memory") && cls.ToString().EndsWith("SystemTrayIcon")
        : cls.ToString() == "Chrome_WidgetWin_1" && title.ToString() == expectedTitle) found.Add(hwnd);
      return true;
    }, IntPtr.Zero);
    return found.ToArray();
  }
}
'@
        $trayWindows = [PMLegacyWindows]::Find([uint32]$oldProcess.Id, $true, '')
        if (-not $trayWindows.Count) { exit 2 }
        $appWindows = @()
        foreach ($edge in @(Get-Process -Name msedge -ErrorAction SilentlyContinue)) {
            $appWindows += [PMLegacyWindows]::Find([uint32]$edge.Id, $false, $LegacyWindowTitle)
        }
        foreach ($window in $appWindows) { [void][PMLegacyWindows]::PostMessage($window, 0x0010, [IntPtr]::Zero, [IntPtr]::Zero) }
        # Allow an existing browser beforeunload dialog to be answered. A
        # cancellation leaves the app running and stops installation.
        $deadline = [DateTime]::UtcNow.AddSeconds(60)
        do {
            $remaining = @($appWindows | Where-Object { [PMLegacyWindows]::IsWindow($_) })
            if (-not $remaining.Count) { break }
            Start-Sleep -Milliseconds 200
        } while ([DateTime]::UtcNow -lt $deadline)
        if ($remaining.Count) { exit 2 }
        foreach ($window in $trayWindows) { [void][PMLegacyWindows]::PostMessage($window, 0x040A, [IntPtr]::Zero, [IntPtr]::Zero) }
    } else { exit 2 }
    if (-not $oldProcess.WaitForExit(60000)) { exit 16 }
    exit 0
} catch {
    # Never log the control token or user content to installer output.
    exit 2
}
