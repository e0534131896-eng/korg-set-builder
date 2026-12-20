#ifndef MyAppVersion
  #define MyAppVersion "1.0.0"
#endif

[Setup]
AppId={{8E7B9C3D-4F2A-4D1E-9A6B-1C2D3E4F5A6B}
AppName=Korg Pa600 Set Builder
AppVersion={#MyAppVersion}
DefaultDirName={localappdata}\Programs\Korg Pa600 Set Builder
DefaultGroupName=Korg Pa600 Set Builder
PrivilegesRequired=lowest
OutputDir=..\dist
OutputBaseFilename=KorgSetBuilder-Setup
Compression=lzma2/ultra64
SolidCompression=yes
WizardStyle=modern
ShowLanguageDialog=auto
SetupIconFile=..\set_builder\assets\app_icon.ico

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"
Name: "hebrew"; MessagesFile: "compiler:Languages\Hebrew.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[Files]
Source: "..\dist\KorgSetBuilder\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\Korg Pa600 Set Builder"; Filename: "{app}\python\pythonw.exe"; Parameters: """{app}\set_builder_mvp.py"""; WorkingDir: "{app}"; IconFilename: "{app}\set_builder\assets\app_icon.ico"
Name: "{autodesktop}\Korg Pa600 Set Builder"; Filename: "{app}\python\pythonw.exe"; Parameters: """{app}\set_builder_mvp.py"""; WorkingDir: "{app}"; IconFilename: "{app}\set_builder\assets\app_icon.ico"; Tasks: desktopicon

[Run]
Filename: "{app}\python\pythonw.exe"; Parameters: """{app}\set_builder_mvp.py"""; WorkingDir: "{app}"; Description: "{cm:LaunchProgram,Korg Pa600 Set Builder}"; Flags: nowait postinstall skipifsilent

[Code]
procedure CurStepChanged(CurStep: TSetupStep);
begin
  if CurStep = ssPostInstall then
  begin
    SaveStringToFile(ExpandConstant('{app}\set_builder\DIST_CHANNEL'), 'installed', False);
  end;
end;
