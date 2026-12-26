#define AppName "个人记忆助手"
#ifndef AppVersion
  #define AppVersion "1.0.29"
#endif
#define AppExe "PersonalMemory.exe"
#define AppIcon "app-icon-" + AppVersion + "-r24.ico"
#define RuntimeDir "pm-" + AppVersion + "-r24"

[Setup]
AppId={{EAD20AA9-2177-4C31-A6F1-01D5F2E29B40}
AppName={#AppName}
AppVersion={#AppVersion}
AppPublisher=Personal Memory
DefaultDirName={localappdata}\Programs\PersonalMemory
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
UsePreviousAppDir=yes
WizardStyle=modern
SetupLogging=yes
AppVerName={#AppName} {#AppVersion} R24
VersionInfoVersion={#AppVersion}.24
WizardImageFile=assets\wizard-large.bmp
WizardSmallImageFile=assets\wizard-small.bmp
SetupIconFile=assets\app.ico
UninstallDisplayIcon={app}\{#AppIcon}
OutputDir=..\dist\installer
OutputBaseFilename=PersonalMemory-Setup-{#AppVersion}-R24-win64
Compression=lzma2
SolidCompression=yes
SetupMutex=PersonalMemorySetupInstaller
CloseApplications=no
RestartApplications=no

[Languages]
Name: "chinesesimplified"; MessagesFile: "languages\ChineseSimplified.isl"

[Tasks]
Name: "desktopicon"; Description: "在桌面创建快捷方式"; GroupDescription: "快捷方式："; Flags: checkedonce

[Files]
Source: "..\dist\plugins\diet.pmplugin"; DestDir: "{app}\可选插件"; Flags: ignoreversion
Source: "..\dist\plugins\ledger.pmplugin"; DestDir: "{app}\可选插件"; Flags: ignoreversion
Source: "..\extensions\README.md"; DestDir: "{app}\可选插件"; DestName: "使用说明.md"; Flags: ignoreversion
Source: "..\dist\PersonalMemory\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "assets\app.ico"; DestDir: "{app}"; DestName: "{#AppIcon}"; Flags: ignoreversion
Source: "repair_shortcuts.ps1"; DestDir: "{app}"; Flags: ignoreversion
Source: "desktop-control.ps1"; DestDir: "{app}"; Flags: ignoreversion
Source: "desktop-control.ps1"; Flags: dontcopy
Source: "..\build\MicrosoftEdgeWebview2Setup.exe"; Flags: dontcopy

[Icons]
Name: "{autoprograms}\个人记忆助手 - 可选插件"; Filename: "{app}\可选插件"
Name: "{autoprograms}\{#AppName}"; Filename: "{app}\{#AppExe}"; IconFilename: "{app}\{#AppIcon}"; IconIndex: 0
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExe}"; IconFilename: "{app}\{#AppIcon}"; IconIndex: 0; Tasks: desktopicon

[Run]
Filename: "{sys}\WindowsPowerShell\v1.0\powershell.exe"; Parameters: "-NoProfile -NonInteractive -ExecutionPolicy Bypass -File ""{app}\repair_shortcuts.ps1"" -AppDirectory ""{app}"" -IconName ""{#AppIcon}"""; Flags: runhidden waituntilterminated
Filename: "{app}\{#AppExe}"; Description: "启动个人记忆助手"; Flags: nowait postinstall skipifsilent

[Code]
var
  InstallGate: THandle;

function CreateMutexW(Attributes: Integer; InitialOwner: Boolean; Name: String): THandle;
  external 'CreateMutexW@kernel32.dll stdcall';
function CloseHandle(Handle: THandle): Boolean;
  external 'CloseHandle@kernel32.dll stdcall';

function UserMutex(Kind: String): String;
begin
  Result := 'Global\PersonalMemory' + Kind + '-' + Lowercase(GetUserNameString);
end;

procedure ReleaseInstallGate;
begin
  if InstallGate <> 0 then begin
    CloseHandle(InstallGate);
    InstallGate := 0;
  end;
end;

function HasWebView2: Boolean;
var
  Version: String;
  Key: String;
begin
  Key := 'Software\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}';
  Result := (RegQueryStringValue(HKCU, Key, 'pv', Version) and (Version <> '') and (Version <> '0.0.0.0')) or
    (RegQueryStringValue(HKLM32, Key, 'pv', Version) and (Version <> '') and (Version <> '0.0.0.0'));
end;

function EnsureWebView2: Boolean;
var
  Code: Integer;
begin
  Result := HasWebView2;
  if Result then exit;
  ExtractTemporaryFile('MicrosoftEdgeWebview2Setup.exe');
  Result := Exec(ExpandConstant('{tmp}\MicrosoftEdgeWebview2Setup.exe'), '/silent /install', '',
    SW_HIDE, ewWaitUntilTerminated, Code);
  Result := Result and HasWebView2;
  if not Result then
    SuppressibleMsgBox('无法安装 Microsoft WebView2 运行环境。请连接网络后重新运行安装包；当前版本尚未被替换。', mbError, MB_OK, IDOK);
end;

function Running: Boolean;
begin
  Result := CheckForMutexes(UserMutex('Singleton')) or
            CheckForMutexes('Local\PersonalMemorySingleton');
end;

function ExitIssue(Code: Integer): String;
begin
  case Code of
    10: Result := '旧版仍在运行，暂未找到启动信息。请等它启动完成，或从系统托盘退出。';
    11: Result := '正在运行的版本与原安装目录不一致。请在系统托盘退出其他目录中的个人记忆助手。';
    12: Result := '旧版后台还未就绪或已经断开。请从系统托盘退出后重试。';
    13: Result := '旧版还有未确认的待办提醒或闹钟。请先在旧版中确认。';
    14: Result := '旧版正在启动或等待退出确认。请回到旧版完成操作。';
    15: Result := '旧版尚未允许退出。请保存内容并等待任务完成，或从系统托盘退出。';
    16: Result := '旧版正在释放程序文件。请稍候重试。';
    else Result := '未能确认旧版已安全退出。请在系统托盘右键点击个人记忆助手并选择退出。';
  end;
end;

function StopRunningApp: String;
var
  Legacy: Boolean;
  MessageText, InstalledDir, Parameters, Helper: String;
  Code, I: Integer;
begin
  Result := '';
  if not Running then exit;
  if WizardSilent then begin
    Result := '旧版仍在运行，静默安装不会自动退出旧版。请先从系统托盘退出。';
    exit;
  end;
  Legacy := CheckForMutexes('Local\PersonalMemorySingleton');
  MessageText := '个人记忆助手仍在运行。是否请求旧版保存并退出，继续升级？' + #13#10 +
    '仅关闭主窗口会让软件留在系统托盘。选择“否”会保留旧版运行。';
  if Legacy then MessageText := MessageText + #13#10#13#10 +
    '旧版没有自动保存检查接口，选择“是”前请先保存编辑并等待任务完成。';
  if MsgBox(MessageText, mbConfirmation, MB_YESNO or MB_DEFBUTTON2) <> IDYES then begin
    Result := '已保留旧版运行。你可以先从系统托盘退出，再点击重试。';
    exit;
  end;
  if not Running then exit;
  if not RegQueryStringValue(HKCU, 'Software\Microsoft\Windows\CurrentVersion\Uninstall\{EAD20AA9-2177-4C31-A6F1-01D5F2E29B40}_is1',
    'InstallLocation', InstalledDir) or (InstalledDir = '') then InstalledDir := ExpandConstant('{app}');
  Helper := ExpandConstant('{tmp}\desktop-control.ps1');
  if not FileExists(Helper) then ExtractTemporaryFile('desktop-control.ps1');
  Parameters := '-NoProfile -NonInteractive -ExecutionPolicy Bypass -File "' +
    Helper + '" -AppExe "' + AddBackslash(InstalledDir) + '{#AppExe}"';
  if Legacy then Parameters := Parameters + ' -AllowLegacy';
  if not Exec(ExpandConstant('{sys}\WindowsPowerShell\v1.0\powershell.exe'), Parameters, '',
    SW_HIDE, ewWaitUntilTerminated, Code) then Code := -1;
  Log(Format('Desktop shutdown check returned %d', [Code]));
  if Code = 0 then begin
    for I := 1 to 50 do begin
      if not Running then exit;
      Sleep(100);
    end;
    Code := 16;
  end;
  if Running then Result := ExitIssue(Code) + #13#10 + '原安装未被替换，处理后请点击重试。';
end;

function InitializeSetup: Boolean;
begin
  InstallGate := CreateMutexW(0, False, UserMutex('Installer'));
  Result := InstallGate <> 0;
  if Result then Result := EnsureWebView2;
end;

function ProbeFile(Path: String; Access, ShareMode, Security, Creation, Flags, Template: LongWord): Integer;
  external 'CreateFileW@kernel32.dll stdcall';

function CheckFile(Path: String; CreateProbe: Boolean): String;
var
  Handle: Integer;
  ErrorCode, I: Integer;
begin
  Result := '';
  if not CreateProbe then begin
    if DirExists(Path) then begin
      Result := '应为文件的位置已有同名目录，请先核对路径：' + #13#10 + Path;
      exit;
    end;
    if not FileExists(Path) then exit;
  end;
  { Probe without truncating files. Allow a short period for scanner handles
    to close. The directory probe is always create-new and delete-on-close. }
  for I := 1 to 8 do begin
    if CreateProbe then
      Handle := ProbeFile(Path, $40010000, 7, 0, 1, $04000100, 0)
    else
      Handle := ProbeFile(Path, $40010000, 7, 0, 3, 0, 0);
    if Handle <> -1 then begin
      CloseHandle(Handle);
      exit;
    end;
    ErrorCode := DLLGetLastError;
    if (ErrorCode <> 5) and (ErrorCode <> 32) and (ErrorCode <> 33) then break;
    Sleep(250);
  end;
  if CreateProbe then Path := ExtractFileDir(Path);
  if (ErrorCode = 32) or (ErrorCode = 33) then
    Result := '文件正在使用。请关闭占用它的旧版窗口、托盘程序或相关预览，再点击重试。'
  else if ErrorCode = 5 then
    Result := '无法写入或替换文件。请确认旧版已退出、文件未设为只读且当前账号有修改权限，或返回选择可写的安装目录。'
  else
    Result := '安装路径不可用。请检查磁盘和目录后重试。';
  Result := Result + #13#10 + Path + #13#10 + Format('Windows 错误 %d，尚未替换程序文件。', [ErrorCode]);
end;

function CheckDirectory(Dir: String): String;
var
  Probe: String;
begin
  Result := '';
  if FileExists(Dir) then begin
    Result := '安装目录与已有文件重名：' + Dir;
    exit;
  end;
  if not DirExists(Dir) then exit;
  Probe := AddBackslash(Dir) + '.pm-write-' + ExtractFileName(ExpandConstant('{tmp}')) + '.tmp';
  Result := CheckFile(Probe, True);
end;

function CheckUpgrade: String;
var
  Root, PluginDir: String;
begin
  Root := AddBackslash(ExpandConstant('{app}'));
  PluginDir := Root + '可选插件\';
  Result := CheckDirectory(Root);
  if Result = '' then Result := CheckFile(Root + '{#AppExe}', False);
  if Result = '' then Result := CheckFile(Root + '{#AppIcon}', False);
  if Result = '' then Result := CheckFile(Root + 'desktop-control.ps1', False);
  if Result = '' then Result := CheckFile(Root + 'repair_shortcuts.ps1', False);
  if Result = '' then Result := CheckDirectory(Root + '{#RuntimeDir}');
  if Result = '' then Result := CheckDirectory(PluginDir);
  if Result = '' then Result := CheckFile(PluginDir + 'diet.pmplugin', False);
  if Result = '' then Result := CheckFile(PluginDir + 'ledger.pmplugin', False);
  if Result = '' then Result := CheckFile(PluginDir + '使用说明.md', False);
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
begin
  { Only request exit after the user commits to installing. A rejected or
    busy request stays on the retry page and never starts replacing files. }
  Result := StopRunningApp;
  if Result = '' then Result := CheckUpgrade;
  if Result <> '' then Log(Result);
end;

procedure CurStepChanged(CurStep: TSetupStep);
var
  Previous: String;
begin
  if CurStep = ssPostInstall then begin
    { Preserve the user's opt-in and repair the path after moving the install. }
    if RegQueryStringValue(HKCU, 'Software\Microsoft\Windows\CurrentVersion\Run', 'PersonalMemory', Previous) then
      RegWriteStringValue(HKCU, 'Software\Microsoft\Windows\CurrentVersion\Run', 'PersonalMemory',
        '"' + ExpandConstant('{app}\{#AppExe}') + '" --autostart');
    ReleaseInstallGate;
  end;
end;

procedure DeinitializeSetup;
begin
  ReleaseInstallGate;
end;

function InitializeUninstall: Boolean;
begin
  { A running app must not lose its program files during uninstall either. }
  Result := not (CheckForMutexes(UserMutex('Singleton')) or CheckForMutexes('Local\PersonalMemorySingleton'));
  if not Result then SuppressibleMsgBox('请先从系统托盘退出个人记忆助手，再卸载。', mbInformation, MB_OK, IDOK);
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
begin
  if CurUninstallStep = usPostUninstall then
    RegDeleteValue(HKCU, 'Software\Microsoft\Windows\CurrentVersion\Run', 'PersonalMemory');
end;
