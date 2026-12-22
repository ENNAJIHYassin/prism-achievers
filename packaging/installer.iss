; SPDX-License-Identifier: GPL-3.0-or-later
; Prism Achievers installer (Inno Setup 6). packaging\build_app.bat compiles it after PyInstaller:
;   ISCC.exe /DAppVersion=0.1.0 packaging\installer.iss   ->   dist\PrismAchieversSetup-0.1.0.exe
; Per-user install, like Discord or VS Code: no administrator rights, ever. (An earlier test build could
; register a task that started the app as administrator; that's unsafe for a folder the user can write to,
; so it's gone, and this installer removes the task where an earlier build left it: one prompt, once.)

#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif
#define AppName "Prism Achievers"
#define OldAppName "Achievement Tracker"
#define AppExe "PrismAchievers.exe"
#define OldAppExe "AchievementTracker.exe"

[Setup]
; Paths below are from the repository's top folder (this file is in packaging\).
SourceDir=..
AppId={{913D02F1-1B4F-4866-AA58-AA41AD57E5B6}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
AppPublisher=Prism Achievers
AppPublisherURL=https://prismachievers.com
AppSupportURL=https://prismachievers.com/help
AppUpdatesURL=https://prismachievers.com/download
; The installer's own file details (right-click > Properties > Details). Antivirus engines that guess
; from a file's traits treat a setup with no publisher details as more suspicious.
VersionInfoCompany=Prism Achievers
VersionInfoDescription=Prism Achievers Setup
VersionInfoProductName=Prism Achievers
VersionInfoProductVersion={#AppVersion}
VersionInfoVersion={#AppVersion}
VersionInfoCopyright=(c) Prism Achievers
DefaultDirName={localappdata}\Programs\{#AppName}
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
; No folder to pick (per-user, like Discord): fewer pages, no "folder exists" question on a reinstall.
DisableDirPage=yes
DirExistsWarning=no
; Installs into the new folder name even when updating a copy installed under the old name.
UsePreviousAppDir=no
UsePreviousGroup=no
PrivilegesRequired=lowest
OutputDir=dist
OutputBaseFilename=PrismAchieversSetup-{#AppVersion}
SetupIconFile=assets\app.ico
; The pictures (packaging/make_brand_assets.py): one per display scaling, Setup picks the closest.
WizardImageFile=assets\wizard-100.bmp,assets\wizard-125.bmp,assets\wizard-150.bmp,assets\wizard-175.bmp,assets\wizard-200.bmp
WizardSmallImageFile=assets\wizard-small-100.bmp,assets\wizard-small-125.bmp,assets\wizard-small-150.bmp,assets\wizard-small-175.bmp,assets\wizard-small-200.bmp
WizardImageStretch=no
WizardImageBackColor=$241914
DisableWelcomePage=no
DisableReadyPage=yes
UninstallDisplayIcon={app}\{#AppExe}
UninstallDisplayName={#AppName}
WizardStyle=modern
Compression=lzma2
SolidCompression=yes
; Windows 10 or 11: Steam itself and the Python runtime inside the app need it. Older Windows gets a clear message.
MinVersion=10.0
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
CloseApplications=no

[Messages]
WelcomeLabel1=Welcome to Prism Achievers
WelcomeLabel2=Achievements for PC games that never had them.%n%nThis installs [name/ver] on your PC. It takes a few seconds and needs nothing else: no settings, no extra programs.
WizardSelectTasks=A couple of options
SelectTasksDesc=Pick what you like.
SelectTasksLabel2="Start with Windows" can also be changed later from the tray icon.
InstallingLabel=Installing Prism Achievers. This takes a few seconds.
FinishedHeadingLabel=Prism Achievers is ready
FinishedLabelNoIcons=It runs in the tray next to the clock (click the ^ arrow if you don't see the prism).%n%nThe first time, your browser opens to link this PC: sign in with Steam and approve. That's all the setup.%n%nThen just play. Achievements pop as you go and show up on your profile.
FinishedLabel=It runs in the tray next to the clock (click the ^ arrow if you don't see the prism).%n%nThe first time, your browser opens to link this PC: sign in with Steam and approve. That's all the setup.%n%nThen just play. Achievements pop as you go and show up on your profile.
ClickFinish=Click Finish to start.

[Tasks]
Name: "startup"; Description: "Start {#AppName} when Windows starts"; GroupDescription: "Options:"
Name: "desktopicon"; Description: "Create a desktop shortcut"; GroupDescription: "Options:"; Flags: unchecked

[Files]
Source: "dist\PrismAchievers\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[InstallDelete]
; Leftovers from the old name ("Achievement Tracker"): its program folder and shortcuts.
Type: filesandordirs; Name: "{localappdata}\Programs\{#OldAppName}"
Type: filesandordirs; Name: "{userprograms}\{#OldAppName}"
Type: files; Name: "{userdesktop}\{#OldAppName}.lnk"
; Steam window snapshots that versions up to 0.2.1 saved by mistake (the Steam panel's dump).
Type: filesandordirs; Name: "{app}\_internal\test-output"
; Where versions up to 0.2.11 kept the sets and the Steam panel (now in sets\ and prism\steam\).
Type: filesandordirs; Name: "{app}\_internal\games"
Type: files; Name: "{app}\_internal\steam_panel.js"

[UninstallDelete]
Type: filesandordirs; Name: "{app}\_internal\test-output"

[Icons]
; AppUserModelID: the same identity the app gives itself (prism/app/tray.py: APP_ID), so Windows shows its
; notifications as "Prism Achievers" with the prism icon.
Name: "{group}\{#AppName}"; Filename: "{app}\{#AppExe}"; AppUserModelID: "PrismAchievers.App"
Name: "{userdesktop}\{#AppName}"; Filename: "{app}\{#AppExe}"; Tasks: desktopicon

[Registry]
; The old name's startup entry is removed (the new one is added below when chosen).
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: none; ValueName: "{#OldAppName}"; Flags: deletevalue
; The same value the tray menu's "Start with Windows" toggles (prism/app/tray.py: APP_NAME, RUN_KEY).
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "{#AppName}"; ValueData: """{app}\{#AppExe}"""; Tasks: startup; Flags: uninsdeletevalue

[Run]
Filename: "{app}\{#AppExe}"; Description: "Launch {#AppName} now"; Flags: nowait postinstall skipifsilent
; The app updating itself (prism/app/updater.py) runs this installer silently with /RESTARTAPP=1: start it again after.
Filename: "{app}\{#AppExe}"; Flags: nowait postinstall; Check: RestartAfterUpdate

[UninstallRun]
; Turns off Steam's debugging flag and removes the startup entry if the app added them itself.
Filename: "{app}\{#AppExe}"; Parameters: "--cleanup"; Flags: runhidden waituntilterminated; RunOnceId: "Cleanup"

[Code]
function RestartAfterUpdate(): Boolean;
begin
  Result := WizardSilent() and (ExpandConstant('{param:RESTARTAPP|0}') = '1');
end;

function AppTool(Params: String; Elevated: Boolean): Integer;
var
  Code: Integer;
  Verb: String;
begin
  { Runs PrismAchievers.exe with a command (prism/app/elevation.py): elevated through Windows' prompt when asked. }
  if Elevated then Verb := 'runas' else Verb := '';
  if ShellExec(Verb, ExpandConstant('{app}\{#AppExe}'), Params, ExpandConstant('{app}'), SW_HIDE,
               ewWaitUntilTerminated, Code) then
    Result := Code
  else
    Result := -1;
end;

procedure CurStepChanged(CurStep: TSetupStep);
begin
  { An earlier test build's administrator task: removed (Windows asks once, only where it exists). }
  if (CurStep = ssPostInstall) and (AppTool('--task-ok', False) = 0) then
    if AppTool('--unregister-task', True) <> 0 then
      Log('The old administrator task could not be removed (prompt declined).');
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
begin
  if (CurUninstallStep = usUninstall) and (AppTool('--task-ok', False) = 0) then
    AppTool('--unregister-task', True);
end;

function RunningTasks(): String;
var
  Code: Integer;
  List: String;
  Text: AnsiString;
begin
  { Every running program's name, lowercase (tasklist lists them all, administrator ones too). Written to a
    file and searched here: no filters or pipes, which some systems (and Wine) don't handle. }
  Result := '';
  List := ExpandConstant('{tmp}\tasks.txt');
  if Exec(ExpandConstant('{cmd}'), '/C tasklist /NH > "' + List + '"', '', SW_HIDE, ewWaitUntilTerminated, Code)
     and LoadStringFromFile(List, Text) then
    Result := Lowercase(String(Text));
  DeleteFile(List);
end;

function AppRunning(): Boolean;
var
  Tasks: String;
begin
  Tasks := RunningTasks();
  Result := (Pos(Lowercase('{#AppExe}'), Tasks) > 0) or (Pos(Lowercase('{#OldAppExe}'), Tasks) > 0);
end;

procedure CloseRunningApp();
var
  Code, I: Integer;
begin
  { The tray app holds its files open: close it before replacing or removing them. Asked politely first
    (--quit, which also reaches a copy running as administrator), without waiting on it: whatever happens,
    after 20 seconds taskkill closes what's left (copies without administrator rights). }
  if not AppRunning() then
    exit;
  Log('{#AppName} is running: asking it to quit.');
  if FileExists(ExpandConstant('{app}\{#AppExe}')) and
     RegValueExists(HKEY_CURRENT_USER, 'Software\Prism Achievers', 'QuitCommand') then
    ShellExec('', ExpandConstant('{app}\{#AppExe}'), '--quit', ExpandConstant('{app}'), SW_HIDE, ewNoWait, Code);
  for I := 1 to 40 do
  begin
    if not AppRunning() then
    begin
      Log('It quit.');
      exit;
    end;
    Sleep(500);
  end;
  Log('Still running after 20 seconds: closing it with taskkill.');
  Exec(ExpandConstant('{sys}\taskkill.exe'), '/F /IM {#AppExe}', '', SW_HIDE, ewWaitUntilTerminated, Code);
  Exec(ExpandConstant('{sys}\taskkill.exe'), '/F /IM {#OldAppExe}', '', SW_HIDE, ewWaitUntilTerminated, Code);
  Sleep(1000);
end;

function StillRunningMessage(Action: String): String;
begin
  Result := '{#AppName} is still running, so it can''t be ' + Action + '.' + #13#10#13#10 +
    'Right-click the {#AppName} icon next to the clock (click the ^ arrow if you don''t see it) and choose Quit. ' +
    'Then click Retry.';
end;

{ Closes the app, and if it's still running (it couldn't be closed: e.g. it runs as administrator and this
  is an older copy without --quit), asks the player to quit it from the tray, as many times as they like.
  Returns '' when it's closed, or why setup stopped. Silent runs (the app updating itself) never ask. }
function MakeSureAppIsClosed(Action: String; Silent: Boolean): String;
begin
  Result := '';
  CloseRunningApp();
  while AppRunning() do
  begin
    Log('{#AppName} could not be closed.');
    if Silent or (MsgBox(StillRunningMessage(Action), mbError, MB_RETRYCANCEL) <> IDRETRY) then
    begin
      Result := '{#AppName} is still running. Quit it from its tray icon (next to the clock), then run this again.';
      exit;
    end;
    CloseRunningApp();
  end;
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
begin
  Result := MakeSureAppIsClosed('installed', WizardSilent());
end;

function InitializeUninstall(): Boolean;
var
  Why: String;
begin
  Why := MakeSureAppIsClosed('removed', UninstallSilent());
  if (Why <> '') and not UninstallSilent() then
    MsgBox(Why, mbInformation, MB_OK);
  Result := Why = '';
end;
