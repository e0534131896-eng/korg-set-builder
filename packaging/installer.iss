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
Name: "arabic"; MessagesFile: "compiler:Languages\Arabic.isl"
Name: "spanish"; MessagesFile: "compiler:Languages\Spanish.isl"
Name: "french"; MessagesFile: "compiler:Languages\French.isl"
Name: "german"; MessagesFile: "compiler:Languages\German.isl"
Name: "italian"; MessagesFile: "compiler:Languages\Italian.isl"
Name: "portuguese"; MessagesFile: "compiler:Languages\Portuguese.isl"
Name: "brazilianportuguese"; MessagesFile: "compiler:Languages\BrazilianPortuguese.isl"
Name: "russian"; MessagesFile: "compiler:Languages\Russian.isl"
Name: "turkish"; MessagesFile: "compiler:Languages\Turkish.isl"
Name: "greek"; MessagesFile: "compiler:Languages\Greek.isl"
Name: "ukrainian"; MessagesFile: "compiler:Languages\Ukrainian.isl"
Name: "polish"; MessagesFile: "compiler:Languages\Polish.isl"
Name: "dutch"; MessagesFile: "compiler:Languages\Dutch.isl"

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
