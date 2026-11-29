; EF Image Tool - Inno Setup installer script
#define AppName "EF Image Tool"
#define AppVersion "1.0.0"
#define AppExe "EF Image Tool.exe"
#define Verb "EFImageTool"

[Setup]
AppId={{6B0F3A52-8E1D-4C4B-9E7A-EF1A6E7700C1}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
AppPublisher=Eyal Filkovsky
AppPublisherURL=https://www.eyalf.com/
AppSupportURL=https://www.eyalf.com/
AppComments=Convert and resize images. Donations: https://paypal.me/filkove
DefaultDirName={autopf}\{#AppName}
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=dist
OutputBaseFilename=EF-Image-Tool-Setup-{#AppVersion}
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
VersionInfoVersion={#AppVersion}
VersionInfoCompany=Eyal Filkovsky
VersionInfoDescription={#AppName} Setup

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "Create a &desktop shortcut"; GroupDescription: "Shortcuts:"
Name: "contextmenu"; Description: "Add ""Convert with EF Image Tool"" to the right-click menu for images and folders"; GroupDescription: "Windows Explorer:"

[Files]
Source: "dist\EF Image Tool\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\{#AppName}"; Filename: "{app}\{#AppExe}"
Name: "{group}\Donate (PayPal)"; Filename: "https://paypal.me/filkove"
Name: "{group}\eyalf.com"; Filename: "https://www.eyalf.com/"
Name: "{group}\Uninstall {#AppName}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExe}"; Tasks: desktopicon

[Registry]
; Folders (right-click a folder, or the background inside a folder)
Root: HKA; Subkey: "Software\Classes\Directory\shell\{#Verb}"; ValueType: string; ValueName: ""; ValueData: "Convert with EF Image Tool"; Tasks: contextmenu; Flags: uninsdeletekey
Root: HKA; Subkey: "Software\Classes\Directory\shell\{#Verb}"; ValueType: string; ValueName: "Icon"; ValueData: """{app}\{#AppExe}"",0"; Tasks: contextmenu
Root: HKA; Subkey: "Software\Classes\Directory\shell\{#Verb}\command"; ValueType: string; ValueName: ""; ValueData: """{app}\{#AppExe}"" ""%1"""; Tasks: contextmenu
Root: HKA; Subkey: "Software\Classes\Directory\Background\shell\{#Verb}"; ValueType: string; ValueName: ""; ValueData: "Convert images here with EF Image Tool"; Tasks: contextmenu; Flags: uninsdeletekey
Root: HKA; Subkey: "Software\Classes\Directory\Background\shell\{#Verb}"; ValueType: string; ValueName: "Icon"; ValueData: """{app}\{#AppExe}"",0"; Tasks: contextmenu
Root: HKA; Subkey: "Software\Classes\Directory\Background\shell\{#Verb}\command"; ValueType: string; ValueName: ""; ValueData: """{app}\{#AppExe}"" ""%V"""; Tasks: contextmenu
#define ImgVerb(Ext) \
  'Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\' + Ext + '\shell\' + Verb + '"; ValueType: string; ValueName: ""; ValueData: "Convert with EF Image Tool"; Tasks: contextmenu; Flags: uninsdeletekey' + NewLine + \
  'Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\' + Ext + '\shell\' + Verb + '"; ValueType: string; ValueName: "Icon"; ValueData: """{app}\' + AppExe + '"",0"; Tasks: contextmenu' + NewLine + \
  'Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\' + Ext + '\shell\' + Verb + '"; ValueType: string; ValueName: "MultiSelectModel"; ValueData: "Player"; Tasks: contextmenu' + NewLine + \
  'Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\' + Ext + '\shell\' + Verb + '\command"; ValueType: string; ValueName: ""; ValueData: """{app}\' + AppExe + '"" ""%1"""; Tasks: contextmenu' + NewLine
#emit ImgVerb(".jpg")
#emit ImgVerb(".jpeg")
#emit ImgVerb(".jfif")
#emit ImgVerb(".png")
#emit ImgVerb(".bmp")
#emit ImgVerb(".gif")
#emit ImgVerb(".webp")
#emit ImgVerb(".tif")
#emit ImgVerb(".tiff")
#emit ImgVerb(".ico")
#emit ImgVerb(".heic")
#emit ImgVerb(".heif")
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
#emit ImgVerb(".rwl")
#emit ImgVerb(".raw")

[Run]
Filename: "{app}\{#AppExe}"; Description: "Launch {#AppName}"; Flags: nowait postinstall skipifsilent
Filename: "https://paypal.me/filkove"; Description: "Support the developer (opens PayPal)"; Flags: shellexec nowait postinstall skipifsilent unchecked
