#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 rinbal
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Taking MyEditor off this computer: Help > Uninstall MyEditor…

One question, asked the same way on every system (see
MainWindow._uninstall), then each system's own way of removing an app:

    Windows   MyEditor's uninstaller, the one Settings > Apps runs, started
              as MyEditor closes. It waits until MyEditor has quit
              (packaging/windows/installer.iss). A note left in the cache
              folder tells it whether to delete the settings too, so it
              asks nothing more.
    macOS     the app moves to the Trash.
    .deb      the system asks for the password and removes the package;
              closing that prompt opens MyEditor again, as it was.
    AppImage  the file, and its menu entry if MyEditor made one, move to
              the Trash.

Everything happens once MyEditor has quit (Uninstaller explains why).

Settings, saved accounts and backups stay unless the person ticks the box,
so installing again brings everything back. When ticked, they go once
MyEditor has quit, because closing writes them one last time: on a Mac and
on Linux a small helper moves them to the Trash, on Windows the uninstaller
deletes them.

Documents are never touched: they live wherever they were saved, never in
MyEditor's own folders.

Where MyEditor can't remove itself (a Mac copy opened from the disk image
or from Downloads, Applications not writable for this account, a .deb
without a password prompt, a copy run from source), the person is told the
few steps to do it by hand, and the install guide shows them in remove mode.
"""

import logging
import os
import posixpath
import shlex
import sys

from PySide6.QtCore import QObject, QProcess, Signal

import appimage_menu
import user_dirs
from i18n import _
from updater import (
    APPIMAGE, DEB, MACOS_APP, SOURCE, WINDOWS_INSTALLER, _deb_installable,
    _wait_for_exit, mac_bundle_path, mac_place,
)

_log = logging.getLogger(__name__)

# The note MyEditor leaves for its Windows uninstaller, in the cache folder
# (always writable, wherever MyEditor itself is installed). The uninstaller
# reads it, deletes it, and does what it says. Keep in step with
# installer.iss.
WINDOWS_NOTE = "uninstalling"
DELETE_SETTINGS = "delete settings"
KEEP_SETTINGS = "keep settings"

# The name the folders get in the Trash, and of the two inside it.
TRASHED_NAME = "MyEditor Settings"
_SETTINGS_PART = "Settings and accounts"
_CACHE_PART = "Backups and logs"

# A named mark that exists while MyEditor is open, so the Windows uninstaller
# can wait for it to close (installer.iss). Keep the name in step there.
RUNNING_MARK = "MyEditorRunning"
# Tells the uninstaller that MyEditor started it, asked, and is closing.
FROM_APP = "/FROMMYEDITOR=1"
_running_mark = None


def mark_running() -> None:
    """On Windows, hold the running mark until MyEditor ends. Windows drops
    it when the process ends, however it ends."""
    global _running_mark
    if sys.platform != "win32" or _running_mark is not None:
        return
    import ctypes
    _running_mark = ctypes.windll.kernel32.CreateMutexW(None, False, RUNNING_MARK)


# -- what this copy can do -----------------------------------------------------

def windows_uninstaller(executable: str = None):
    """The uninstaller Inno Setup put beside MyEditor, or None."""
    folder = os.path.dirname(os.path.abspath(executable or sys.executable))
    try:
        names = sorted(n for n in os.listdir(folder)
                       if n.lower().startswith("unins") and n.lower().endswith(".exe"))
    except OSError:
        return None
    return os.path.join(folder, names[-1]) if names else None


def offers_settings_choice(kind: str, *, executable: str = None) -> bool:
    """Whether the question offers to delete the settings too. Not for a
    Windows install for all users: its uninstaller runs with an
    administrator's rights, maybe another person's, and leaves every
    settings folder alone (installer.iss)."""
    if kind != WINDOWS_INSTALLER:
        return True
    # An install for one person lives in their own %LOCALAPPDATA%\Programs;
    # one for all users in Program Files. (os.access can't tell: on Windows
    # it reads only the read-only flag, not who may write.)
    own = os.environ.get("LOCALAPPDATA", "")
    if not own:
        return False
    folder = os.path.normcase(os.path.abspath(executable or sys.executable))
    return folder.startswith(os.path.normcase(os.path.abspath(own)) + os.sep)


def removes_itself(kind: str, *, executable: str = None) -> bool:
    """Whether Help > Uninstall MyEditor… can remove this copy by itself."""
    if kind == WINDOWS_INSTALLER:
        return windows_uninstaller(executable) is not None
    if kind == MACOS_APP:
        bundle = mac_bundle_path(executable)
        return (mac_place(executable) == "applications"
                and os.access(posixpath.dirname(bundle), os.W_OK)
                and os.access(bundle, os.W_OK))
    if kind == DEB:
        return _deb_installable()
    if kind == APPIMAGE:
        path = os.environ.get("APPIMAGE", "")
        return bool(path) and os.access(os.path.dirname(path) or ".", os.W_OK)
    return False


# -- the words -----------------------------------------------------------------

def what_happens(kind: str) -> str:
    """The first sentence of the question: what Uninstall will do."""
    if kind == MACOS_APP:
        return _("MyEditor closes and moves to the Trash.")
    if kind == DEB:
        return _("MyEditor closes, and your computer asks for your password to remove it.")
    if kind == APPIMAGE:
        return _("MyEditor closes, and its file moves to the Trash.")
    return _("MyEditor closes and removes itself from this computer.")


def by_hand(kind: str, *, executable: str = None) -> str:
    """What to do instead, for a copy that can't remove itself."""
    if kind == MACOS_APP:
        place = mac_place(executable)
        if place == "disk image":
            return _("This copy runs from the disk image, so it was never installed. "
                     "Quit MyEditor, eject the Install MyEditor disk, and move the "
                     "downloaded file to the Trash.")
        if place == "download":
            return _("This copy runs from where it was downloaded. Quit MyEditor, "
                     "then move it from that folder to the Trash.")
        return _("Quit MyEditor, then drag it from Applications to the Trash. "
                 "Your Mac may ask for an administrator’s password.")
    if kind == DEB:
        return _("Quit MyEditor and remove it with your software app, or run this "
                 "in a terminal: sudo apt remove my-editor")
    if kind == WINDOWS_INSTALLER:
        return _("Quit MyEditor, then open Settings > Apps > Installed apps, "
                 "find MyEditor, and choose Uninstall.")
    if kind == APPIMAGE:
        return _("Quit MyEditor, then delete its AppImage file.")
    if kind == SOURCE:
        return _("This copy runs from its source code. To remove it, quit MyEditor "
                 "and delete the folder it is in.")
    return _("Quit MyEditor, then delete the folder it is in.")


# -- removing --------------------------------------------------------------------

class Uninstaller(QObject):
    """Removes this copy once MyEditor has quit. ``removed`` means the
    window should now close; ``failed`` carries what to show instead, and
    nothing was removed.

    Nothing is moved while MyEditor still runs: closing reads its own files
    (and writes the settings) one last time. So a small helper waits for
    MyEditor to end and then removes it, the way the updater swaps a new
    version in. On Windows that helper is the uninstaller itself.
    """

    removed = Signal()
    failed = Signal(str)

    def __init__(self, kind: str, parent=None, *, executable: str = None):
        super().__init__(parent)
        self.kind = kind
        self._executable = executable

    def start(self, delete_settings: bool) -> None:
        if self.kind == WINDOWS_INSTALLER:
            self._start_windows(delete_settings)
            return
        script = self.script(delete_settings)
        started = False
        if script:
            started, _pid = QProcess.startDetached("sh", ["-c", script])
        if not started:
            self.failed.emit(by_hand(self.kind, executable=self._executable))
            return
        self.removed.emit()

    def script(self, delete_settings: bool, *, pid: int = None, home: str = None) -> str:
        """The helper for a Mac app, the .deb or the AppImage ("" for any
        other copy)."""
        pid = pid or os.getpid()
        home = home or os.path.expanduser("~")
        settings = settings_script(str(user_dirs.config_dir()), str(user_dirs.cache_dir()),
                                   mac=self.kind == MACOS_APP, home=home) \
            if delete_settings else ""
        if self.kind == MACOS_APP:
            return mac_removal_script(pid, mac_bundle_path(self._executable), settings)
        if self.kind == DEB:
            return deb_removal_script(pid, settings)
        if self.kind == APPIMAGE:
            return appimage_removal_script(pid, os.environ.get("APPIMAGE", ""), settings)
        return ""

    # Windows: the uninstaller does the removing, once MyEditor has quit.
    def _start_windows(self, delete_settings: bool):
        uninstaller = windows_uninstaller(self._executable)
        note = user_dirs.cache_dir() / WINDOWS_NOTE
        written = False
        if uninstaller is not None:
            try:
                note.parent.mkdir(parents=True, exist_ok=True)
                note.write_text(DELETE_SETTINGS if delete_settings else KEEP_SETTINGS,
                                encoding="utf-8")
                written = True
            except OSError:
                # Without it the uninstaller would neither wait for MyEditor
                # nor know the answer: better not to start it at all.
                _log.exception("the note for the uninstaller could not be written")
        started = False
        if written:
            # /SILENT: the question was asked here, so only a small progress
            # window shows. The uninstaller waits until MyEditor has closed.
            started, _pid = QProcess.startDetached(uninstaller,
                                                   ["/SILENT", "/SUPPRESSMSGBOXES", FROM_APP])
        if not started:
            try:
                note.unlink()
            except OSError:
                pass
            self.failed.emit(by_hand(self.kind))
            return
        self.removed.emit()


# Each helper is built as a string by a pure function, so tests run exactly
# what will run, against stand-in folders.
#
# Nothing is ever deleted for good because the Trash refused it: the
# settings go back where they were, and MyEditor opens again and says it
# was not removed (NOT_REMOVED).

NOT_REMOVED = "MYEDITOR_NOT_REMOVED"

# macOS: the Trash through the system's own call, as the Finder does it: a
# free name when one is taken, and Put Back works. Fails (exit 1) when the
# item could not be moved.
_MAC_TRASH = ("osascript -l JavaScript -e 'function run(argv) { "
              'ObjC.import("Foundation"); '
              "if (!$.NSFileManager.defaultManager"
              ".trashItemAtURLResultingItemURLError($.NSURL.fileURLWithPath(argv[0]), "
              'null, null)) throw new Error("not moved") }\' {path} >/dev/null 2>&1')


def trash_command(quoted: str, *, mac: bool) -> str:
    """A shell command that moves ``quoted`` (already quoted) into the Trash
    and fails when it could not: on Linux through gio or trash-put, the
    freedesktop Trash."""
    if mac:
        return _MAC_TRASH.replace("{path}", quoted)
    return f"{{ gio trash {quoted} 2>/dev/null || trash-put {quoted} 2>/dev/null; }}"


def mac_removal_script(pid: int, bundle: str, settings: str) -> str:
    """Wait for MyEditor to quit, move the app into the Trash, then the
    settings if asked. If the app can't be moved, it opens again and says so."""
    q = shlex.quote(bundle)
    return (
        _wait_for_exit(pid)
        + f'if {trash_command(q, mac=True)}; then {settings or ":"}; '
        f'else open --env {NOT_REMOVED}=1 {q} || open {q}; fi'
    )


def deb_removal_script(pid: int, settings: str, *, launcher: str = "/usr/bin/my-editor") -> str:
    """Wait for MyEditor to quit, then let the system remove the package,
    asking for the password. Closing the password prompt opens MyEditor again
    as if nothing happened; any other failure opens it and says so."""
    q = shlex.quote(launcher)
    return (
        _wait_for_exit(pid)
        + 'pkexec apt-get remove -y my-editor; code=$?; '
        f'if [ $code -eq 0 ]; then {settings or ":"}; '
        f'elif [ $code -eq 126 ] || [ $code -eq 127 ]; then exec {q}; '
        f'else {NOT_REMOVED}=1 exec {q}; fi'
    )


def appimage_removal_script(pid: int, appimage: str, settings: str) -> str:
    """Wait for MyEditor to quit, put its file in the Trash (deleted where the
    system has no Trash: it is only the program, downloaded again in a
    moment) and take its menu entry out, then the settings if asked."""
    q = shlex.quote
    menu = " ".join(q(str(p)) for p in (appimage_menu.entry_path(), appimage_menu.icon_path()))
    return (
        _wait_for_exit(pid)
        + f'if {trash_command(q(appimage), mac=False)} || rm -f {q(appimage)}; '
        f'then rm -f {menu}; {settings or ":"}; fi'
    )


def settings_script(config: str, cache: str, *, mac: bool, home: str) -> str:
    """Put MyEditor's two folders in the Trash as one folder, "MyEditor
    Settings". If the Trash refuses it, both go back where they were."""
    q = shlex.quote
    parts = ((_SETTINGS_PART, config), (_CACHE_PART, cache))
    into = "".join(f'if [ -e {q(folder)} ]; then mv {q(folder)} "$box"/{q(name)}; fi; '
                   for name, folder in parts)
    back = "".join(f'if [ -e "$box"/{q(name)} ]; then mv "$box"/{q(name)} {q(folder)}; fi; '
                   for name, folder in parts)
    return (
        f'work=$(mktemp -d {q(posixpath.join(home, ".myeditor-removing.XXXXXX"))}) && '
        f'box="$work"/{q(TRASHED_NAME)} && mkdir "$box" && {{ {into}'
        f'if ! {trash_command(chr(34) + "$box" + chr(34), mac=mac)}; then {back}'
        f'rmdir "$box"; fi; rmdir "$work"; }}'
    )


# -- accounts whose key only this computer has ------------------------------------

def accounts_with_saved_keys(profiles, vault) -> list:
    """The names of the accounts whose private key is kept on this computer,
    in the order the account list has them. Deleting the settings deletes
    those keys."""
    names = []
    for profile in profiles:
        if profile.is_local and vault.has(profile.user_pubkey):
            names.append(profile.display_name or profile.npub_short())
    return names
