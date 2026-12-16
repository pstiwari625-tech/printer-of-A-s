; Inno Setup Script for Printer of A's — Windows Shop Print Agent
; Produces a single Adobe-style PrinterOfAs-Setup.exe installer (No Admin rights required)

[Setup]
AppId={{8D4F3C21-6A9B-4E12-B102-98451234ABCD}
AppName=Printer of A's Print Agent
AppVersion=1.2.1
AppPublisher=Printer of A's
AppPublisherURL=https://printer-of-a-s.onrender.com
DefaultDirName={localappdata}\PrinterOfAs\App
DefaultGroupName=Printer of A's
PrivilegesRequired=lowest
CloseApplications=force
RestartApplications=no
OutputDir=..\dist
OutputBaseFilename=PrinterOfAs-Setup
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
DisableProgramGroupPage=yes

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "Create a &Desktop shortcut"; GroupDescription: "Additional shortcuts:"
Name: "autostart"; Description: "Start automatically when Windows boots"; GroupDescription: "Startup:"

[Files]
Source: "..\dist\PrinterOfAs-Agent.exe"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{group}\Printer of A's Print Agent"; Filename: "{app}\PrinterOfAs-Agent.exe"
Name: "{autodesktop}\Printer of A's Print Agent"; Filename: "{app}\PrinterOfAs-Agent.exe"; Tasks: desktopicon

[Registry]
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "PrinterOfAsAgent"; ValueData: """{app}\PrinterOfAs-Agent.exe"""; Flags: uninsdeletevalue; Tasks: autostart

[Run]
Filename: "{app}\PrinterOfAs-Agent.exe"; Description: "Launch Printer of A's Print Agent now"; Flags: nowait postinstall skipifsilent

[Code]
function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  ResultCode: Integer;
begin
  Exec('taskkill.exe', '/F /IM PrinterOfAs-Agent.exe', '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
  Result := '';
end;
