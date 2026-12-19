; Inno Setup script for Kulo: a normal Windows installer around the PyInstaller build in dist\Kulo\.
; Built by .github/workflows/release.yml:  iscc /DAppVersion=1.2.3 kulo\packaging\Kulo.iss
; It installs per user by default (no admin prompt), adds Kulo to the Start menu and to "Open with" for PDFs
; without taking over the default PDF app, and uninstalls cleanly.

#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif

[Setup]
AppId={{6F1C5B8E-6B1E-4E39-9E8F-4B4C1D5A9A11}
AppName=Kulo
AppVersion={#AppVersion}
AppPublisher=devyaegis
AppPublisherURL=https://github.com/devyaegis/Adobo-Suite
DefaultDirName={autopf}\Kulo
DefaultGroupName=Adobo Suite
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
OutputDir=..\dist
OutputBaseFilename=Kulo-{#AppVersion}-setup
SetupIconFile=..\build\kulo.ico
UninstallDisplayIcon={app}\Kulo.exe
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
LicenseFile=..\LICENSE.md
CloseApplications=yes
RestartApplications=no
ArchitecturesInstallIn64BitMode=x64compatible

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; Flags: unchecked

[Files]
Source: "..\dist\Kulo\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion

[Icons]
Name: "{group}\Kulo"; Filename: "{app}\Kulo.exe"
Name: "{autodesktop}\Kulo"; Filename: "{app}\Kulo.exe"; Tasks: desktopicon

[Registry]
; "Open with" for PDF, EPUB and CBZ; the user's default app is left alone
Root: HKA; Subkey: "Software\Classes\Kulo.Document"; ValueType: string; ValueData: "Document"; Flags: uninsdeletekey
Root: HKA; Subkey: "Software\Classes\Kulo.Document\DefaultIcon"; ValueType: string; ValueData: "{app}\Kulo.exe,0"
Root: HKA; Subkey: "Software\Classes\Kulo.Document\shell\open\command"; ValueType: string; ValueData: """{app}\Kulo.exe"" ""%1"""
Root: HKA; Subkey: "Software\Classes\.pdf\OpenWithProgids"; ValueType: string; ValueName: "Kulo.Document"; ValueData: ""; Flags: uninsdeletevalue
Root: HKA; Subkey: "Software\Classes\.epub\OpenWithProgids"; ValueType: string; ValueName: "Kulo.Document"; ValueData: ""; Flags: uninsdeletevalue
Root: HKA; Subkey: "Software\Classes\.cbz\OpenWithProgids"; ValueType: string; ValueName: "Kulo.Document"; ValueData: ""; Flags: uninsdeletevalue
Root: HKA; Subkey: "Software\Classes\Applications\Kulo.exe\SupportedTypes"; ValueType: string; ValueName: ".pdf"; ValueData: ""; Flags: uninsdeletekey

[Run]
Filename: "{app}\Kulo.exe"; Description: "Open Kulo"; Flags: nowait postinstall skipifsilent
