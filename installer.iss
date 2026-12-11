; Script generated for DeepX Vision Downloader
#define MyAppName "DeepX Vision Downloader"
#define MyAppVersion "2.6.7"
#define MyAppPublisher "Junaid Ali"
#define MyAppExeName "DeepX Vision Downloader.exe"

[Setup]
AppId={{8B1D4F1E-9C3A-4E2F-81A2-7B3D5E4C9F1A}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher={#MyAppPublisher}
DefaultDirName={autopf}\{#MyAppName}
DefaultGroupName={#MyAppName}
AllowNoIcons=yes
OutputDir=dist_installer
OutputBaseFilename=DeepX_Vision_Downloader_Pro_Setup_v{#MyAppVersion}
SetupIconFile=assets\app_icon.ico
Compression=lzma2/ultra64
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
PrivilegesRequired=admin
DisableProgramGroupPage=yes
CloseApplications=yes
RestartApplications=no
UninstallDisplayIcon={app}\{#MyAppExeName}

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[Files]
Source: "dist\DeepX Vision Downloader\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "assets\app_icon.ico"; DestDir: "{app}\assets"; Flags: ignoreversion
Source: "browser_extension\*"; DestDir: "{app}\browser_extension"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; IconFilename: "{app}\{#MyAppExeName}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; IconFilename: "{app}\{#MyAppExeName}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "{cm:LaunchProgram,{#StringChange(MyAppName, '&', '&&')}}"; Flags: nowait postinstall skipifsilent

[Code]
procedure RunSilentUninstallerIfExists(const UninstExe: String);
var
  ResultCode: Integer;
begin
  if FileExists(UninstExe) then
  begin
    Exec(UninstExe, '/VERYSILENT /SUPPRESSMSGBOXES /NORESTART', '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
    Sleep(500);
  end;
end;

procedure CleanupUninstallRegKey(const RootKey: Integer; const SubKey: String);
var
  UninstCmd: String;
  ResultCode: Integer;
begin
  if RegKeyExists(RootKey, SubKey) then
  begin
    if RegQueryStringValue(RootKey, SubKey, 'UninstallString', UninstCmd) then
    begin
      StringChangeEx(UninstCmd, '"', '', True);
      UninstCmd := Trim(UninstCmd);
      if FileExists(UninstCmd) then
      begin
        Exec(UninstCmd, '/VERYSILENT /SUPPRESSMSGBOXES /NORESTART', '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
        Sleep(500);
      end;
    end;
    RegDeleteKeyIncludingSubkeys(RootKey, SubKey);
  end;
end;

procedure CurStepChanged(CurStep: TSetupStep);
var
  ResultCode: Integer;
  OldDir32, OldDir64, OldDirUser, RegSubKey: String;
begin
  if CurStep = ssInstall then
  begin
    { 1. Force-close any running instances so files are never locked }
    Exec('taskkill.exe', '/F /IM "DeepX Vision Downloader.exe"', '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
    Exec('taskkill.exe', '/F /IM "TikTok_Drama_Link_Grabber.exe"', '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
    Sleep(800);

    OldDir32 := ExpandConstant('{pf32}\DeepX Vision Downloader');
    OldDir64 := ExpandConstant('{pf64}\DeepX Vision Downloader');
    OldDirUser := ExpandConstant('{localappdata}\Programs\DeepX Vision Downloader');

    { 2. Run official silent uninstaller if present in any old install directory }
    RunSilentUninstallerIfExists(OldDir32 + '\unins000.exe');
    RunSilentUninstallerIfExists(OldDir64 + '\unins000.exe');
    RunSilentUninstallerIfExists(OldDirUser + '\unins000.exe');

    { 3. Clean up all old Uninstall Registry entries (32-bit, 64-bit, and Per-User) }
    RegSubKey := 'SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\{8B1D4F1E-9C3A-4E2F-81A2-7B3D5E4C9F1A}_is1';
    CleanupUninstallRegKey(HKCU, RegSubKey);
    CleanupUninstallRegKey(HKLM, RegSubKey);
    CleanupUninstallRegKey(HKLM, 'SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall\{8B1D4F1E-9C3A-4E2F-81A2-7B3D5E4C9F1A}_is1');

    { 4. Forcefully delete any leftover files/folders from previous installations }
    if DirExists(OldDir32) then
      DelTree(OldDir32, True, True, True);
    if DirExists(OldDir64) then
      DelTree(OldDir64, True, True, True);
    if DirExists(OldDirUser) then
      DelTree(OldDirUser, True, True, True);

    { 5. Remove stale Desktop and Start Menu shortcuts pointing to old versions }
    DeleteFile(ExpandConstant('{commondesktop}\DeepX Vision Downloader.lnk'));
    DeleteFile(ExpandConstant('{userdesktop}\DeepX Vision Downloader.lnk'));
    if DirExists(ExpandConstant('{commonprograms}\DeepX Vision Downloader')) then
      DelTree(ExpandConstant('{commonprograms}\DeepX Vision Downloader'), True, True, True);
    if DirExists(ExpandConstant('{userprograms}\DeepX Vision Downloader')) then
      DelTree(ExpandConstant('{userprograms}\DeepX Vision Downloader'), True, True, True);
  end;
end;
