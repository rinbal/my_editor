; Inno Setup script for MyEditor (Windows installer wizard).
;
; Build (after `pyinstaller packaging\my_editor.spec` produced dist\my-editor\):
;     iscc /DMyAppVersion=1.0.0 packaging\windows\installer.iss
; CI passes the version extracted from constants.py. If omitted, the default
; below is used so the script still compiles standalone.
;
; Produces: dist\my-editor-<version>-windows-setup.exe
; Per-user install (no admin / no UAC prompt): installs under the user's
; Local AppData, adds a Start Menu shortcut and an uninstaller.
;
; The wizard and the uninstaller speak English or German, picked from the
; Windows language without asking. This file is UTF-8 with a byte order
; mark, which Inno Setup needs to read the German text.

#ifndef MyAppVersion
  #define MyAppVersion "1.0.0"
#endif
#define MyAppName "MyEditor"
#define MyAppExeName "my-editor.exe"
#define MyAppPublisher "rinbal"
#define MyAppURL "https://github.com/rinbal/my_editor"

[Setup]
; Stable AppId so upgrades replace the prior version and the uninstaller is tracked.
AppId={{A7F3C2E1-9B4D-4E6A-8C1F-2D5B7E9A0C34}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppVerName={#MyAppName} {#MyAppVersion}
AppPublisher={#MyAppPublisher}
AppPublisherURL={#MyAppURL}
AppSupportURL={#MyAppURL}

; Per-user install: no administrator rights, no UAC elevation prompt.
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
DefaultDirName={autopf}\my-editor
DefaultGroupName={#MyAppName}
DisableProgramGroupPage=yes
AllowNoIcons=yes

; Fewer clicks for non-technical users: the install location is fixed (per-user),
; so skip the folder-selection and the pre-install summary pages. The Welcome,
; task checkboxes, progress and finish pages remain.
DisableDirPage=yes
DisableReadyPage=yes

; Only Windows 10 and later are supported (the PySide6 / Python 3.12 runtime),
; so fail with a clear message on older Windows instead of crashing at launch.
MinVersion=10.0

; On an upgrade, offer to close a running MyEditor, then relaunch it afterwards,
; instead of failing with a "file in use" error.
CloseApplications=yes
RestartApplications=yes

; Notify the shell so file-type icons refresh when the associations below are on.
ChangesAssociations=yes

; The language follows Windows, without a question first.
ShowLanguageDialog=no

; Installer appearance and output.
WizardStyle=modern
SetupIconFile=..\icons\icon.ico
UninstallDisplayIcon={app}\{#MyAppExeName}
UninstallDisplayName={#MyAppName}
Compression=lzma2/max
SolidCompression=yes
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=..\..\dist
OutputBaseFilename=my-editor-{#MyAppVersion}-windows-setup

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"
Name: "german"; MessagesFile: "compiler:Languages\German.isl"

[CustomMessages]
english.DesktopIcon=Create a desktop shortcut
english.ShortcutsGroup=Additional shortcuts:
english.AssociationsGroup=File associations:
english.AssociateFiles=Open .md and .txt files with %1
english.AssociatePdf=Add %1 to "Open with" for .pdf files
english.TextDocument=Text Document
english.PdfDocument=PDF Document
english.StillOpen=MyEditor is still open.%n%nQuit MyEditor, then click Retry.
english.DeleteSettings=Also delete your MyEditor settings and saved accounts?%n%nYour documents stay where they are. A private key saved in MyEditor is deleted too, so back it up first if you still need it.%n%nClick No to keep them. Then installing MyEditor again brings everything back.
german.DesktopIcon=Verknüpfung auf dem Desktop erstellen
german.ShortcutsGroup=Weitere Verknüpfungen:
german.AssociationsGroup=Dateizuordnungen:
german.AssociateFiles=.md- und .txt-Dateien mit %1 öffnen
german.AssociatePdf=%1 zu „Öffnen mit“ für .pdf-Dateien hinzufügen
german.TextDocument=Textdokument
german.PdfDocument=PDF-Dokument
german.StillOpen=MyEditor ist noch geöffnet.%n%nBeenden Sie MyEditor und klicken Sie dann auf Wiederholen.
german.DeleteSettings=Auch Ihre MyEditor-Einstellungen und gespeicherten Konten löschen?%n%nIhre Dokumente bleiben, wo sie sind. Ein in MyEditor gespeicherter privater Schlüssel wird ebenfalls gelöscht. Sichern Sie ihn vorher, wenn Sie ihn noch brauchen.%n%nKlicken Sie auf Nein, um sie zu behalten. Dann ist nach einer neuen Installation alles wieder da.

[Tasks]
; Desktop shortcut on by default: the target audience relies on it to relaunch.
Name: "desktopicon"; Description: "{cm:DesktopIcon}"; GroupDescription: "{cm:ShortcutsGroup}"
; File association stays opt-in so the installer never quietly hijacks .md / .txt.
Name: "associatefiles"; Description: "{cm:AssociateFiles,{#MyAppName}}"; GroupDescription: "{cm:AssociationsGroup}"; Flags: unchecked
; PDF stays opt-in too, and only adds an "Open with" entry (OpenWithProgids),
; never claiming the .pdf default away from the user's PDF reader.
Name: "associatepdf"; Description: "{cm:AssociatePdf,{#MyAppName}}"; GroupDescription: "{cm:AssociationsGroup}"; Flags: unchecked

[Files]
; The whole PyInstaller onedir folder.
Source: "..\..\dist\my-editor\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion

[Icons]
Name: "{autoprograms}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; Tasks: desktopicon

[Registry]
; Optional per-user (HKCU, no admin needed) file association for .md and .txt.
Root: HKCU; Subkey: "Software\Classes\myeditor.textfile"; ValueType: string; ValueName: ""; ValueData: "{cm:TextDocument}"; Tasks: associatefiles; Flags: uninsdeletekey
Root: HKCU; Subkey: "Software\Classes\myeditor.textfile\DefaultIcon"; ValueType: string; ValueName: ""; ValueData: "{app}\{#MyAppExeName},0"; Tasks: associatefiles
Root: HKCU; Subkey: "Software\Classes\myeditor.textfile\shell\open\command"; ValueType: string; ValueName: ""; ValueData: """{app}\{#MyAppExeName}"" ""%1"""; Tasks: associatefiles
Root: HKCU; Subkey: "Software\Classes\.md\OpenWithProgids"; ValueType: string; ValueName: "myeditor.textfile"; ValueData: ""; Tasks: associatefiles; Flags: uninsdeletevalue
Root: HKCU; Subkey: "Software\Classes\.txt\OpenWithProgids"; ValueType: string; ValueName: "myeditor.textfile"; ValueData: ""; Tasks: associatefiles; Flags: uninsdeletevalue
; Per-user "Open with" entry for PDFs (read-only viewer).
Root: HKCU; Subkey: "Software\Classes\myeditor.pdffile"; ValueType: string; ValueName: ""; ValueData: "{cm:PdfDocument}"; Tasks: associatepdf; Flags: uninsdeletekey
Root: HKCU; Subkey: "Software\Classes\myeditor.pdffile\DefaultIcon"; ValueType: string; ValueName: ""; ValueData: "{app}\{#MyAppExeName},0"; Tasks: associatepdf
Root: HKCU; Subkey: "Software\Classes\myeditor.pdffile\shell\open\command"; ValueType: string; ValueName: ""; ValueData: """{app}\{#MyAppExeName}"" ""%1"""; Tasks: associatepdf
Root: HKCU; Subkey: "Software\Classes\.pdf\OpenWithProgids"; ValueType: string; ValueName: "myeditor.pdffile"; ValueData: ""; Tasks: associatepdf; Flags: uninsdeletevalue

[Run]
; No skipifsilent: the in-app updater installs with /SILENT and relies on this
; entry to relaunch MyEditor once the update finishes. Interactive installs still
; show this as the "Launch MyEditor" checkbox on the final page.
Filename: "{app}\{#MyAppExeName}"; Description: "{cm:LaunchProgram,{#MyAppName}}"; Flags: nowait postinstall

[Code]
// Removing MyEditor: Settings > Apps and Help > Uninstall MyEditor… (removal.py)
// both end here.
//
// MyEditor holds a named mark while it is open (removal.RUNNING_MARK). The
// uninstaller can't close an app by itself, so it waits for the mark to go,
// or asks the person to quit MyEditor; it never removes files still in use.
//
// When MyEditor started the uninstaller (/FROMMYEDITOR=1, removal.FROM_APP),
// it asked its own question first and left the answer in a note in its cache
// folder (removal.WINDOWS_NOTE). Then nothing more is asked. Otherwise the uninstaller asks once, at the end,
// whether to delete the settings too; No is the default, and a silent
// uninstall (scripts, winget) always keeps them. An update never runs the
// uninstaller: it installs over the old version.
//
// An install for all users is removed with an administrator's rights, maybe
// another person's: {%USERPROFILE} need not be the person who uses
// MyEditor, so such an uninstall leaves every settings folder alone (and
// MyEditor offers no settings choice for it).
//
// The German custom messages say "Sie", as Inno's own German texts do.
const
  RunningMark = 'MyEditorRunning';
  NoteFile = '\.cache\my_editor\uninstalling';
  // How long to wait for MyEditor to finish closing after it started this:
  // closing ends its connections and saves, slower on an old computer.
  CloseWaitMs = 60000;

var
  FromApp: Boolean;
  DeleteSettings: Boolean;

function MyEditorIsOpen(): Boolean;
begin
  Result := CheckForMutexes(RunningMark);
end;

function InitializeUninstall(): Boolean;
var
  Note: String;
  Answer: AnsiString;
  Waited: Integer;
begin
  Result := True;
  DeleteSettings := False;
  // Help > Uninstall MyEditor… starts this with /FROMMYEDITOR=1; only then
  // does the note count, so a note left over can never decide anything.
  FromApp := ExpandConstant('{param:FROMMYEDITOR|0}') = '1';
  if FromApp then
  begin
    Note := ExpandConstant('{%USERPROFILE}') + NoteFile;
    if (GetEnv('USERPROFILE') <> '') and LoadStringFromFile(Note, Answer) then
    begin
      DeleteSettings := (Trim(String(Answer)) = 'delete settings') and not IsAdminInstallMode();
      DeleteFile(Note);
    end;
    Waited := 0;
    while MyEditorIsOpen() and (Waited < CloseWaitMs) do
    begin
      Sleep(250);
      Waited := Waited + 250;
    end;
  end;
  while MyEditorIsOpen() do
  begin
    // Started from MyEditor (with /SILENT): the person waits for this, so
    // say it even then. MsgBox is never suppressed, unlike
    // SuppressibleMsgBox. A truly silent uninstall just stops.
    if UninstallSilent() and not FromApp then
    begin
      Result := False;
      Exit;
    end;
    if MsgBox(CustomMessage('StillOpen'), mbError, MB_RETRYCANCEL) = IDCANCEL then
    begin
      Result := False;
      Exit;
    end;
  end;
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
begin
  if (CurUninstallStep <> usPostUninstall) or IsAdminInstallMode()
     or (GetEnv('USERPROFILE') = '') then
    Exit;
  if not FromApp and not UninstallSilent() then
    DeleteSettings := MsgBox(CustomMessage('DeleteSettings'), mbConfirmation,
                             MB_YESNO or MB_DEFBUTTON2) = IDYES;
  if DeleteSettings then
  begin
    DelTree(ExpandConstant('{%USERPROFILE}\.config\my_editor'), True, True, True);
    DelTree(ExpandConstant('{%USERPROFILE}\.cache\my_editor'), True, True, True);
  end;
end;
