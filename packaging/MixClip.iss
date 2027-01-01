; MixClip's installer (Inno Setup 6). First: .venv\Scripts\python packaging\build.py. Then:
;   "%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe" packaging\MixClip.iss   ->   dist\MixClip-Setup-<version>.exe
; For one person, in their own Programs folder: no administrator needed. What a person makes with MixClip (settings,
; logos, the list of sets) is in %LOCALAPPDATA%\MixClip and beside their videos, and neither an update nor the uninstaller touches it.
; /DTrial makes a copy with its own name and icons, to try out beside a real one.
#define Version "1.1.1"
#ifdef Trial
  #define Name "MixClip Trial"
  #define Id "{{7A1D2C54-6B0E-4C53-9C1B-3E5B7C0F9A12}"
#else
  #define Name "MixClip"
  #define Id "{{B3B7A0B6-52E1-4B0C-8C55-7C2D4E7A61F3}"
#endif

[Setup]
AppId={#Id}
AppName={#Name}
AppVersion={#Version}
AppVerName={#Name} {#Version}
AppPublisher=gonzo-bit
AppPublisherURL=https://github.com/gonzo-bit/mixclip
AppSupportURL=https://github.com/gonzo-bit/mixclip/issues
VersionInfoVersion={#Version}
DefaultDirName={localappdata}\Programs\{#Name}
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0.17763
DisableProgramGroupPage=yes
DisableWelcomePage=no
AppMutex=MixClipRunning
CloseApplications=no
OutputDir=..\dist
OutputBaseFilename={#StringChange(Name, " ", "-")}-Setup-{#Version}
SetupIconFile=..\ui\mixclip.ico
UninstallDisplayIcon={app}\ui\mixclip.ico
WizardStyle=modern
Compression=lzma2/max
SolidCompression=yes
LZMANumBlockThreads=6

[Messages]
WelcomeLabel2=This will install [name/ver] on your computer.%n%nIt finds the drops, stops and blends in a filmed DJ set and cuts vertical clips that start and end on the bar. Everything runs on this computer; only the song names are asked online (Shazam).%n%nIt needs about 2.3 GB, plus about 2 GB for each hour of video you give it.
SetupAppRunningError=%1 is still running, so Setup can't replace it yet.%n%nClose the MixClip window. If you connected an AI app to MixClip, such as Claude or Codex, quit that app too: closing its window may not be enough. If MixClip was finishing an export, wait for it to end.%n%nThen click OK to continue, or Cancel to exit.
UninstallAppRunningError=%1 is still running, so it can't be removed yet.%n%nClose the MixClip window. If you connected an AI app to MixClip, such as Claude or Codex, quit that app too: closing its window may not be enough. If MixClip was finishing an export, wait for it to end.%n%nThen click OK to continue, or Cancel to exit.

[Tasks]
Name: desktopicon; Description: "Put an icon on the Desktop"

[InstallDelete]
; an update starts clean, so nothing of the old version is left in the new one (only ever in a MixClip folder)
Type: filesandordirs; Name: "{app}\python\Lib"; Check: IsMixClip
Type: filesandordirs; Name: "{app}\engine\mixclip"; Check: IsMixClip
Type: filesandordirs; Name: "{app}\ui\fonts"; Check: IsMixClip

[Files]
Source: "build\MixClip\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion

[Icons]
Name: "{userprograms}\{#Name}"; Filename: "{app}\python\pythonw.exe"; Parameters: """{app}\tools\launch.pyw"""; WorkingDir: "{app}"; IconFilename: "{app}\ui\mixclip.ico"; AppUserModelID: "MixClip.App"; Comment: "Clip the drops out of a filmed DJ set"
Name: "{userdesktop}\{#Name}"; Filename: "{app}\python\pythonw.exe"; Parameters: """{app}\tools\launch.pyw"""; WorkingDir: "{app}"; IconFilename: "{app}\ui\mixclip.ico"; AppUserModelID: "MixClip.App"; Comment: "Clip the drops out of a filmed DJ set"; Tasks: desktopicon

[Run]
Filename: "{app}\python\pythonw.exe"; Parameters: """{app}\tools\launch.pyw"""; WorkingDir: "{app}"; Description: "Open MixClip now"; Flags: postinstall nowait skipifsilent

[UninstallDelete]
; small files Python's packages wrote for themselves while MixClip ran
Type: filesandordirs; Name: "{app}\python\Lib\site-packages"
Type: dirifempty; Name: "{app}\python\Lib"
Type: dirifempty; Name: "{app}\python"
Type: dirifempty; Name: "{app}"

[Code]
function IsMixClip: Boolean;
begin
  Result := FileExists(ExpandConstant('{app}\tools\launch.pyw')) and FileExists(ExpandConstant('{app}\engine\mixclip\api.py'));
end;
