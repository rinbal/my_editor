#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# SPDX-FileCopyrightText: 2026 rinbal
# SPDX-License-Identifier: AGPL-3.0-or-later

# MyEditor built by rinbal


import os
import sys
from PySide6.QtCore import QEvent
from PySide6.QtWidgets import QApplication
from PySide6.QtGui import QIcon
from PySide6.QtNetwork import QLocalSocket
import constants
import diagnostics
import file_paths
import i18n
from resources import resource_path
from main_thread_gc import GuiThreadCollector
from quit_signals import QuitOnSignal
import theme

# Windows looks for a program in the current folder first, which is that of
# the document the app was opened with: no pdflatex.exe beside a paper is run
# for LaTeX's (nor an Rscript.exe for R's).
if sys.platform == "win32":
    os.environ["NoDefaultCurrentDirectoryInExePath"] = "1"

# The language is chosen before any module that holds texts is imported:
# many texts are constants, read once when their module loads. A change
# of the setting applies on the next start.
i18n.install(i18n.chosen_language())

from main_window import MainWindow  # noqa: E402
import removal  # noqa: E402


class EditorApplication(QApplication):
    """QApplication subclass that handles macOS Finder file-open (odoc) events.

    When a user double-clicks a document in Finder, macOS does not pass the
    path as a command-line argument. Qt receives it as a QFileOpenEvent
    instead. A cold launch can deliver this event before the main window
    exists, so paths are buffered here until register_main_window() is
    called."""

    def __init__(self, argv):
        super().__init__(argv)
        self._main_window = None
        self._pending_paths = []

    def event(self, event):
        if event.type() == QEvent.Type.FileOpen:
            path = event.file()
            if not path:
                return True
            if self._main_window is not None:
                self._main_window.open_path(path)
                self._main_window.raise_()
                self._main_window.activateWindow()
            else:
                self._pending_paths.append(path)
            return True
        return super().event(event)

    def register_main_window(self, win):
        self._main_window = win
        for path in self._pending_paths:
            win.open_path(path)
        self._pending_paths.clear()

    def quit_application(self):
        """Quit as File > Quit does once the window is there (it asks about
        unsaved work); before that there is nothing to ask about. False when
        the person kept editing."""
        if self._main_window is not None:
            return self._main_window.quit_application()
        self.quit()
        return True


def _forward_to_running_instance(path: str) -> bool:
    """Send a file path to an already-running instance via a local socket.
    Returns True if a running instance was found and the path was forwarded."""
    socket = QLocalSocket()
    socket.connectToServer(constants.IPC_SERVER_NAME)
    if not socket.waitForConnected(300):
        return False
    socket.write((path + "\n").encode("utf-8"))
    socket.waitForBytesWritten(300)
    socket.disconnectFromServer()
    return True


def main():
    # First, so even a failure while starting up is in the log.
    diagnostics.install(constants.APP_VERSION)
    app = EditorApplication(sys.argv)
    # Ctrl+C in the terminal, or a request to stop, quits as Quit does;
    # from the start, so one that comes while the window is made still does.
    quitting = QuitOnSignal(app.quit_application, parent=app)
    # Garbage is collected on this thread only, never on a worker's: Qt
    # objects must be destroyed on the thread they belong to.
    GuiThreadCollector(app)
    # Qt's own words (file dialogs, standard buttons) in the same language.
    i18n.install_qt_translations(app)
    app.setApplicationName(constants.APP_DISPLAY_NAME)
    # Deliberately NOT setting applicationDisplayName: Qt's Linux platform
    # plugins (xcb, wayland) append it to every window title via
    # QPlatformWindow::formatWindowTitle with an em-dash separator, turning
    # "Save Changes?" into "Save Changes? - MyEditor" and truncating it on
    # narrow dialogs. The Windows and macOS plugins never did this, so the
    # suffix was Linux-only noise. applicationName still identifies the app
    # to the desktop; the About box and welcome page use APP_DISPLAY_NAME
    # from constants directly.
    app.setApplicationVersion(constants.APP_VERSION)
    # Link the window to the installed .desktop launcher so Linux desktops show
    # the app icon in the dock / task switcher instead of a generic one. No-op
    # on Windows and macOS.
    app.setDesktopFileName("my-editor")
    app.setWindowIcon(QIcon(resource_path("packaging/icons/icon-256.png")))
    # Fusion honors the QPalette consistently on every OS, so un-styled
    # widgets (message boxes, input dialogs, the tab scroller) follow the
    # in-app light/dark theme instead of the native platform look. The
    # authoritative palette is set from MainWindow._apply_theme during
    # startup and on every toggle; see theme.apply_app_theme.
    app.setStyle(theme.AppStyle("Fusion"))
    # Every widget given a style sheet is polished at once, so Qt forgets
    # its style sheet with it (theme.install_style_sheet_guard).
    theme.install_style_sheet_guard(app)

    # A build proving it is whole (the release workflow runs this on every
    # bundle): no window, no other instance contacted, just the checks.
    if "--self-test" in sys.argv[1:]:
        import self_test
        sys.exit(self_test.run())

    # Absolute before it is handed on: the running window started in
    # another folder, so a relative path would mean another file there.
    initial_path = file_paths.normalize(sys.argv[1]) if len(sys.argv) > 1 else None

    if initial_path and _forward_to_running_instance(initial_path):
        sys.exit(0)

    # While this mark exists, the Windows uninstaller waits (removal.py).
    removal.mark_running()

    win = MainWindow(initial_path)
    win.show()
    app.register_main_window(win)
    sys.exit(quitting.exit_status(app.exec()))


if __name__ == "__main__":
    main()
