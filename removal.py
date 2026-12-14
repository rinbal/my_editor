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
    .deb      the system asks for the password and removes the package.
    AppImage  the file, and its menu entry if MyEditor made one, move to
              the Trash.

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

from PySide6.QtCore import QFile, QObject, QProcess, Signal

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

# pkexec's answer when the person closed the password prompt (pkexec(1)).
_PKEXEC_DISMISSED = 126


# A named mark that exists while MyEditor is open, so the Windows uninstaller
# can wait for it to close (installer.iss). Keep the name in step there.
RUNNING_MARK = "MyEditorRunning"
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
        return _("Your computer asks for your password, then MyEditor is removed.")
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
    """Removes this copy. ``removed`` means the window should now close;
    ``failed`` carries one sentence to show, and nothing was removed;
    ``cancelled`` means the person closed the password prompt."""

    removed = Signal()
    failed = Signal(str)
    cancelled = Signal()

    def __init__(self, kind: str, parent=None, *, executable: str = None):
        super().__init__(parent)
        self.kind = kind
        self._executable = executable
        self._delete_settings = False
        self._process = None

    def start(self, delete_settings: bool) -> None:
        self._delete_settings = delete_settings
        if self.kind == WINDOWS_INSTALLER:
            self._start_windows()
        elif self.kind == MACOS_APP:
            self._trash(mac_bundle_path(self._executable),
                        _("MyEditor couldn’t move itself to the Trash. Quit MyEditor, "
                          "then drag it from Applications to the Trash."))
        elif self.kind == APPIMAGE:
            self._trash(os.environ.get("APPIMAGE", ""),
                        _("MyEditor couldn’t move its file to the Trash. Quit MyEditor, "
                          "then delete the AppImage file."))
        elif self.kind == DEB:
            self._remove_package()
        else:
            self.failed.emit(by_hand(self.kind, executable=self._executable))

    # Windows: the uninstaller does the removing, once MyEditor has quit.
    def _start_windows(self):
        uninstaller = windows_uninstaller(self._executable)
        note = user_dirs.cache_dir() / WINDOWS_NOTE
        try:
            note.parent.mkdir(parents=True, exist_ok=True)
            note.write_text(DELETE_SETTINGS if self._delete_settings else KEEP_SETTINGS,
                            encoding="utf-8")
        except OSError:
            _log.exception("the note for the uninstaller could not be written")
        started = False
        if uninstaller is not None:
            # /SILENT: the question was asked here, so only a small progress
            # window shows. The uninstaller waits until MyEditor has closed.
            started, _pid = QProcess.startDetached(uninstaller,
                                                   ["/SILENT", "/SUPPRESSMSGBOXES"])
        if not started:
            try:
                note.unlink()
            except OSError:
                pass
            self.failed.emit(by_hand(self.kind))
            return
        self.removed.emit()

    def _trash(self, path: str, failure: str):
        if not path or not QFile(path).moveToTrash():
            self.failed.emit(failure)
            return
        if self.kind == APPIMAGE:
            appimage_menu.remove()
        self._settings_after_quit()
        self.removed.emit()

    def _remove_package(self):
        self._process = QProcess(self)
        self._process.finished.connect(self._package_removed)
        self._process.errorOccurred.connect(self._package_not_started)
        self._process.start("pkexec", ["apt-get", "remove", "-y", "my-editor"])

    def _package_not_started(self, error):
        if error == QProcess.ProcessError.FailedToStart:
            self.failed.emit(by_hand(self.kind))

    def _package_removed(self, code, _status):
        if code == 0:
            self._settings_after_quit()
            self.removed.emit()
        elif code == _PKEXEC_DISMISSED:
            self.cancelled.emit()
        else:
            self.failed.emit(_("MyEditor couldn’t be removed. Remove it with your "
                               "software app, or run this in a terminal: "
                               "sudo apt remove my-editor"))

    def _settings_after_quit(self):
        if not self._delete_settings:
            return
        script = settings_cleanup_script(
            os.getpid(), str(user_dirs.config_dir()), str(user_dirs.cache_dir()),
            mac=sys.platform == "darwin")
        started, _pid = QProcess.startDetached("sh", ["-c", script])
        if not started:
            _log.error("the helper that moves the settings to the Trash did not start")


def settings_cleanup_script(pid: int, config: str, cache: str, *, mac: bool,
                            home: str = None) -> str:
    """Wait for MyEditor to quit, then put its two folders in the Trash as
    one folder, "MyEditor Settings".

    On a Mac the folder goes into ~/.Trash under a free name. On Linux
    ``gio trash`` (or ``trash-put``) files it the freedesktop way; with
    neither, the folders are deleted. Built as a string so tests run
    exactly what will run, against stand-in folders.
    """
    q = shlex.quote
    home = home or os.path.expanduser("~")
    lines = [
        _wait_for_exit(pid),
        f'work=$(mktemp -d {q(posixpath.join(home, ".myeditor-removing.XXXXXX"))}) || exit 1; ',
        f'box="$work"/{q(TRASHED_NAME)}; mkdir "$box" || exit 1; ',
    ]
    for name, folder in ((_SETTINGS_PART, config), (_CACHE_PART, cache)):
        lines.append(f'if [ -e {q(folder)} ]; then mv {q(folder)} "$box"/{q(name)}; fi; ')
    if mac:
        trash = posixpath.join(home, ".Trash")
        lines.append(
            f'dest={q(posixpath.join(trash, TRASHED_NAME))}; n=2; '
            f'while [ -e "$dest" ]; do dest={q(posixpath.join(trash, TRASHED_NAME))}" $n"; '
            f'n=$((n+1)); done; '
            f'mkdir -p {q(trash)}; mv "$box" "$dest" || rm -rf "$box"; ')
    else:
        lines.append('gio trash "$box" 2>/dev/null || trash-put "$box" 2>/dev/null '
                     '|| rm -rf "$box"; ')
    lines.append('rm -rf "$work"')
    return "".join(lines)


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
