; installer.iss — Inno Setup script for SlideQueue, run by build_installer.py:
;     ISCC /DAppVersion=<version> installer.iss
;
; RECREATED 2026-11-05: the original script was lost with the old PC. The AppId, names and
; install folder are read from the installed 1.2.9, so this setup upgrades that install in place.
; Everything else is a plain default and may differ from the original.

#ifndef AppVersion
  #define AppVersion "1.16.0"
#endif
; Which build of that version (legacy/version.py says why). Windows' list of programs shows the version alone;
; Setup's own file version and file name carry the build, so two builds that are tried are told apart.
#ifndef AppBuild
  #define AppBuild "0"
#endif
; Build 0 is the published one: its Setup is named by the version alone, as 1.15.0's was.
#if AppBuild == "0"
  #define SetupName "SlideQueue_Setup_" + AppVersion
#else
  #define SetupName "SlideQueue_Setup_" + AppVersion + "_build" + AppBuild
#endif
; 1.14.0: who publishes it. build_installer.py passes these from legacy/version.py.
#ifndef AppPublisher
  #define AppPublisher "OnQue"
#endif
#ifndef AppURL
  #define AppURL "https://onque.io"
#endif
#ifndef AppYear
  #define AppYear "2026"
#endif

[Setup]
AppId={{A3F2B1C4-9D0E-4F6A-8B7C-2E5D1A3F4B0C}
AppName=SlideQueue
AppVersion={#AppVersion}
AppPublisher={#AppPublisher}
AppPublisherURL={#AppURL}
AppSupportURL={#AppURL}
AppCopyright=Copyright (C) {#AppYear} {#AppPublisher}
VersionInfoVersion={#AppVersion}.{#AppBuild}
VersionInfoCompany={#AppPublisher}
VersionInfoDescription=SlideQueue Setup
VersionInfoProductName=SlideQueue
VersionInfoCopyright=Copyright (C) {#AppYear} {#AppPublisher}
DefaultDirName={autopf}\SlideQueue
DefaultGroupName=SlideQueue
UninstallDisplayIcon={app}\SlideQueue.exe
OutputDir=installer_output
OutputBaseFilename={#SetupName}
SetupIconFile=files\slidequeue_icon.ico
Compression=lzma2
SolidCompression=yes
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
WizardStyle=modern
; 1.14.0: the licence page, only when the publisher has written files\LICENSE.txt (the build passes it).
#ifdef LicenseFile
LicenseFile={#LicenseFile}
#endif
; 1.14.0: the wizard's pictures, made by build_installer.py from the app's icon.
#ifdef WizardImage
WizardImageFile={#WizardImage}
WizardSmallImageFile={#WizardSmallImage}
#endif
; 1.14.0: with a code-signing certificate set up, Setup signs itself and its uninstaller. "sq" is the
; sign tool build_installer.py hands to ISCC (/Ssq=...); without a certificate none of this is compiled.
#ifdef Sign
SignTool=sq
SignedUninstaller=yes
#endif
; 1.10.1: never install (or uninstall) while SlideQueue runs, also when it only sits in the tray. This is the
; lock the app itself holds (single_instance.py): Setup asks to close SlideQueue and waits, and a silent
; setup ends with an error instead of replacing files under a running program.
AppMutex=Local\OnQue.SlideQueue.lock

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked

[InstallDelete]
; 1.10.1: the old version's program files go before the new ones are copied. Until now the new files were
; copied over the old and nothing was removed, so a PC kept the files of every library an older version
; shipped. Only the program's own folder: settings (in AppData) and anything else here are not touched.
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "dist\SlideQueue\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\SlideQueue"; Filename: "{app}\SlideQueue.exe"
Name: "{group}\Uninstall SlideQueue"; Filename: "{uninstallexe}"
Name: "{autodesktop}\SlideQueue"; Filename: "{app}\SlideQueue.exe"; Tasks: desktopicon

[Run]
; Windows Firewall (1.9.1): let SlideQueue in on every kind of network, so Windows never asks at the first
; start and OnQue Room Control and the room's other SlideQueue can reach this PC. A "Cancel" on Windows' own
; question in the past leaves a block rule, which wins over any allow rule: every rule for this program is
; removed first, then one allow rule is added. Setup already runs as administrator.
Filename: "{sys}\netsh.exe"; Parameters: "advfirewall firewall delete rule name=all program=""{app}\SlideQueue.exe"""; Flags: runhidden; StatusMsg: "Setting up Windows Firewall..."
Filename: "{sys}\netsh.exe"; Parameters: "advfirewall firewall add rule name=""SlideQueue"" dir=in action=allow program=""{app}\SlideQueue.exe"" enable=yes profile=any"; Flags: runhidden; StatusMsg: "Setting up Windows Firewall..."
Filename: "{app}\SlideQueue.exe"; Description: "{cm:LaunchProgram,SlideQueue}"; Flags: nowait postinstall skipifsilent

[UninstallRun]
Filename: "{sys}\netsh.exe"; Parameters: "advfirewall firewall delete rule name=""SlideQueue"" program=""{app}\SlideQueue.exe"""; Flags: runhidden; RunOnceId: "SlideQueueFirewall"
