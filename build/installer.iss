; EF Image Tool - Inno Setup 6 installer script
; build\build_windows.ps1 compiles it and passes /DAppVersion=<the version in app\version.py>.
#define AppName "EF Image Tool"
#ifndef AppVersion
  #define AppVersion "1.0.4"
#endif
#define AppExe "EF Image Tool.exe"
#define Verb "EFImageTool"
#define AppUserModelID "Filkovsky.EFImageTool"

[Setup]
; A later install keeps the boxes the person picked before (the Explorer options, the desktop shortcut)
UsePreviousTasks=yes
AppId={{6B0F3A52-8E1D-4C4B-9E7A-EF1A6E7700C1}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
AppPublisher=Eyal Filkovsky
AppPublisherURL=https://www.eyalf.com/
AppSupportURL=https://www.eyalf.com/
AppComments=Convert and resize pictures.
DefaultDirName={autopf}\{#AppName}
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
; Install mode (DEC-106). The installer asks "Just me" or "Everyone on this PC", with Everyone picked first.
; Just me goes in the user's own folder. Everyone goes in Program Files, and Windows asks for approval for an Everyone install and for an update of one.
; An update keeps the mode of the first install (UsePreviousPrivileges), so an update never switches it.
; A silent install from a script can still pass /CURRENTUSER to choose Just me.
PrivilegesRequired=admin
PrivilegesRequiredOverridesAllowed=commandline dialog
UsePreviousPrivileges=yes
; Qt 6 needs Windows 10 version 1809 or later
MinVersion=10.0.17763
; The 64-bit build only. Windows on ARM runs it through emulation, so it installs there too.
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputBaseFilename=EF-Image-Tool-Setup-{#AppVersion}
OutputDir=dist
SetupIconFile=..\app\assets\app.ico
UninstallDisplayIcon={app}\{#AppExe}
UninstallDisplayName={#AppName}
WizardStyle=modern
WizardImageFile=wizard_large.bmp
WizardSmallImageFile=wizard_small.bmp
Compression=lzma2/max
SolidCompression=yes
ChangesAssociations=yes
CloseApplications=yes
RestartApplications=no
VersionInfoVersion={#AppVersion}
VersionInfoCompany=Eyal Filkovsky
VersionInfoDescription={#AppName} Setup
#ifdef SIGN
; Signing: build_windows.ps1 passes /DSIGN and /Sefsign=<signtool command> when a signing account is set up
SignTool=efsign
SignedUninstaller=yes
#endif

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
; The desktop shortcut starts ticked. The two Explorer options start unticked (Piece 8, section 8).
; Moving them to the Ready page waits for 1.1.0.
Name: "desktopicon"; Description: "Create a &desktop shortcut"; GroupDescription: "Shortcuts:"
Name: "contextmenu"; Description: "Add ""Convert with EF Image Tool"" to the right-click menu for pictures and folders"; GroupDescription: "Windows Explorer:"; Flags: unchecked
Name: "sendto"; Description: "Add EF Image Tool to the Send to menu (use it for more than 100 pictures at once)"; GroupDescription: "Windows Explorer:"; Flags: unchecked

[InstallDelete]
; A new version replaces the program folder completely, so no file of an older version is left behind
Type: filesandordirs; Name: "{app}\_internal"
; Version 1.0.3 made a Donate shortcut in the Start menu. An update removes it (DEC-138, DEC-139).
; {group} is this installer's own Start menu folder, for a Just me or an Everyone install.
Type: files; Name: "{group}\Donate*.url"

[Files]
Source: "dist\EF Image Tool\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\{#AppName}"; Filename: "{app}\{#AppExe}"; AppUserModelID: "{#AppUserModelID}"
Name: "{group}\eyalf.com"; Filename: "https://www.eyalf.com/"
Name: "{group}\Uninstall {#AppName}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExe}"; Tasks: desktopicon; AppUserModelID: "{#AppUserModelID}"
Name: "{usersendto}\{#AppName}"; Filename: "{app}\{#AppExe}"; Tasks: sendto

[Registry]
; Folders (right-click a folder, or the background inside a folder)
Root: HKA; Subkey: "Software\Classes\Directory\shell\{#Verb}"; ValueType: string; ValueName: ""; ValueData: "Convert with EF Image Tool"; Tasks: contextmenu; Flags: uninsdeletekey
Root: HKA; Subkey: "Software\Classes\Directory\shell\{#Verb}"; ValueType: string; ValueName: "Icon"; ValueData: """{app}\{#AppExe}"",0"; Tasks: contextmenu
Root: HKA; Subkey: "Software\Classes\Directory\shell\{#Verb}\command"; ValueType: string; ValueName: ""; ValueData: """{app}\{#AppExe}"" ""%1"""; Tasks: contextmenu
Root: HKA; Subkey: "Software\Classes\Directory\Background\shell\{#Verb}"; ValueType: string; ValueName: ""; ValueData: "Convert pictures here with EF Image Tool"; Tasks: contextmenu; Flags: uninsdeletekey
Root: HKA; Subkey: "Software\Classes\Directory\Background\shell\{#Verb}"; ValueType: string; ValueName: "Icon"; ValueData: """{app}\{#AppExe}"",0"; Tasks: contextmenu
Root: HKA; Subkey: "Software\Classes\Directory\Background\shell\{#Verb}\command"; ValueType: string; ValueName: ""; ValueData: """{app}\{#AppExe}"" ""%V"""; Tasks: contextmenu
; Installing again with the right-click option turned off removes what an earlier install added
Root: HKA; Subkey: "Software\Classes\Directory\shell\{#Verb}"; Flags: deletekey; Tasks: not contextmenu
Root: HKA; Subkey: "Software\Classes\Directory\Background\shell\{#Verb}"; Flags: deletekey; Tasks: not contextmenu
#define ImgVerb(Ext) \
  'Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\' + Ext + '\shell\' + Verb + '"; ValueType: string; ValueName: ""; ValueData: "Convert with EF Image Tool"; Tasks: contextmenu; Flags: uninsdeletekey' + NewLine + \
  'Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\' + Ext + '\shell\' + Verb + '"; ValueType: string; ValueName: "Icon"; ValueData: """{app}\' + AppExe + '"",0"; Tasks: contextmenu' + NewLine + \
  'Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\' + Ext + '\shell\' + Verb + '"; ValueType: string; ValueName: "MultiSelectModel"; ValueData: "Player"; Tasks: contextmenu' + NewLine + \
  'Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\' + Ext + '\shell\' + Verb + '\command"; ValueType: string; ValueName: ""; ValueData: """{app}\' + AppExe + '"" ""%1"""; Tasks: contextmenu' + NewLine + \
  'Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\' + Ext + '\shell\' + Verb + '"; Flags: deletekey; Tasks: not contextmenu' + NewLine
; The same list as INPUT_EXTS in app\converter.py (tests\test_build_files.py checks that they match)
#emit ImgVerb(".jpg")
#emit ImgVerb(".jpeg")
#emit ImgVerb(".jpe")
#emit ImgVerb(".jfif")
#emit ImgVerb(".png")
#emit ImgVerb(".bmp")
#emit ImgVerb(".dib")
#emit ImgVerb(".gif")
#emit ImgVerb(".webp")
#emit ImgVerb(".tif")
#emit ImgVerb(".tiff")
#emit ImgVerb(".ico")
#emit ImgVerb(".heic")
#emit ImgVerb(".heif")
#emit ImgVerb(".hif")
#emit ImgVerb(".avif")
#emit ImgVerb(".cr2")
#emit ImgVerb(".cr3")
#emit ImgVerb(".crw")
#emit ImgVerb(".nef")
#emit ImgVerb(".nrw")
#emit ImgVerb(".arw")
#emit ImgVerb(".srf")
#emit ImgVerb(".sr2")
#emit ImgVerb(".dng")
#emit ImgVerb(".orf")
#emit ImgVerb(".rw2")
#emit ImgVerb(".raf")
#emit ImgVerb(".pef")
#emit ImgVerb(".srw")
#emit ImgVerb(".3fr")
#emit ImgVerb(".erf")
#emit ImgVerb(".kdc")
#emit ImgVerb(".dcr")
#emit ImgVerb(".mrw")
#emit ImgVerb(".x3f")
#emit ImgVerb(".iiq")
#emit ImgVerb(".mos")
#emit ImgVerb(".rwl")
#emit ImgVerb(".raw")

[Run]
Filename: "{app}\{#AppExe}"; Description: "Launch {#AppName}"; Flags: nowait postinstall skipifsilent

[Code]
// Uninstall: ask whether to delete the settings, presets and logs too. The answer defaults to No.
procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  Settings, Logs: String;
begin
  if CurUninstallStep = usPostUninstall then
  begin
    Settings := ExpandConstant('{userappdata}\{#AppName}');
    Logs := ExpandConstant('{localappdata}\{#AppName}');
    if (not UninstallSilent()) and (DirExists(Settings) or DirExists(Logs)) then
      if MsgBox('Also delete your EF Image Tool settings, presets and logs?' + #13#10#13#10 +
                'Choose No to keep them for the next time you install EF Image Tool.',
                mbConfirmation, MB_YESNO or MB_DEFBUTTON2) = IDYES then
      begin
        DelTree(Settings, True, True, True);
        DelTree(Logs, True, True, True);
      end;
  end;
end;
