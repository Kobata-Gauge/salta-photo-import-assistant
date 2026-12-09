[Setup]
AppId=SaltaPhotoImportAssistant
AppName=Salta 写真取込アシスタント
AppVersion=0.0.2
DefaultDirName={localappdata}\Programs\SaltaPhotoImport
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=..\releases
OutputBaseFilename=SaltaPhotoImport-0.0.2-Setup
Compression=lzma2/fast
SolidCompression=yes
CloseApplications=no

[Languages]
Name: "japanese"; MessagesFile: "compiler:Languages\Japanese.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked

[Files]
Source: "{#Stage}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{userprograms}\Salta 写真取込アシスタント"; Filename: "{app}\runtime\pythonw.exe"; Parameters: """{app}\app\salta_dial_workbench.py"""; WorkingDir: "{app}"
Name: "{userdesktop}\Salta 写真取込アシスタント"; Filename: "{app}\runtime\pythonw.exe"; Parameters: """{app}\app\salta_dial_workbench.py"""; WorkingDir: "{app}"; Tasks: desktopicon

[Run]
Filename: "{app}\runtime\pythonw.exe"; Parameters: """{app}\app\salta_dial_workbench.py"""; WorkingDir: "{app}"; Description: "{cm:LaunchProgram,Salta 写真取込アシスタント}"; Flags: postinstall nowait skipifsilent
