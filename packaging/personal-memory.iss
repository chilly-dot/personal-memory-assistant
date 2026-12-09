#define AppName "个人记忆助手"
#ifndef AppVersion
  #define AppVersion "1.0.28"
#endif
#define AppExe "PersonalMemory.exe"
#define AppIcon "app-icon-" + AppVersion + ".ico"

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
WizardImageFile=assets\wizard-large.bmp
WizardSmallImageFile=assets\wizard-small.bmp
SetupIconFile=assets\app.ico
UninstallDisplayIcon={app}\{#AppIcon}
OutputDir=..\dist\installer
OutputBaseFilename=PersonalMemory-Setup-{#AppVersion}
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
Source: "..\dist\PersonalMemory\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "assets\app.ico"; DestDir: "{app}"; DestName: "{#AppIcon}"; Flags: ignoreversion
Source: "repair_shortcuts.ps1"; DestDir: "{app}"; Flags: ignoreversion
Source: "desktop-control.ps1"; DestDir: "{app}"; Flags: ignoreversion
Source: "desktop-control.ps1"; Flags: dontcopy
Source: "..\build\MicrosoftEdgeWebview2Setup.exe"; Flags: dontcopy

[Icons]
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

function StopRunningApp: Boolean;
var
  Legacy: Boolean;
  MessageText, InstalledDir, Parameters: String;
  Code: Integer;
begin
  Legacy := CheckForMutexes('Local\PersonalMemorySingleton');
  Result := not (Legacy or CheckForMutexes(UserMutex('Singleton')));
  if Result then exit;
  if WizardSilent then begin
    Result := False;
    exit;
  end;
  MessageText := '安装新版本需要退出当前运行的个人记忆助手。是否允许自动退出并继续安装？' + #13#10 +
    '选择“否”会取消安装，当前软件继续运行。';
  if Legacy then MessageText := MessageText + #13#10#13#10 +
    '当前旧版本没有自动保存检查接口。请先保存编辑并等待任务完成，或确认放弃未保存内容，再选择“是”。安装器会自动关闭旧界面和旧后台，无需手动退出。';
  if MsgBox(MessageText, mbConfirmation, MB_YESNO or MB_DEFBUTTON2) <> IDYES then begin
    Result := False;
    exit;
  end;
  if not RegQueryStringValue(HKCU, 'Software\Microsoft\Windows\CurrentVersion\Uninstall\{EAD20AA9-2177-4C31-A6F1-01D5F2E29B40}_is1',
    'InstallLocation', InstalledDir) then InstalledDir := ExpandConstant('{localappdata}\Programs\PersonalMemory');
  ExtractTemporaryFile('desktop-control.ps1');
  Parameters := '-NoProfile -NonInteractive -ExecutionPolicy Bypass -File "' +
    ExpandConstant('{tmp}\desktop-control.ps1') + '" -AppExe "' + AddBackslash(InstalledDir) + '{#AppExe}"';
  if Legacy then Parameters := Parameters + ' -AllowLegacy';
  Result := Exec(ExpandConstant('{sys}\WindowsPowerShell\v1.0\powershell.exe'), Parameters, '',
    SW_HIDE, ewWaitUntilTerminated, Code);
  Result := Result and (Code = 0) and not CheckForMutexes(UserMutex('Singleton')) and
    not CheckForMutexes('Local\PersonalMemorySingleton');
  if not Result then
    MsgBox('已停止安装，当前版本没有被替换。可能取消了退出、还有任务正在运行，或退出检查未完成；请在软件中处理后重新运行安装包。', mbInformation, MB_OK);
end;

function InitializeSetup: Boolean;
begin
  InstallGate := CreateMutexW(0, False, UserMutex('Installer'));
  Result := InstallGate <> 0;
  if Result then Result := EnsureWebView2;
  if Result then Result := StopRunningApp;
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
begin
  Result := '';
  if not StopRunningApp then Result := '软件尚未安全退出，安装已取消。';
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
