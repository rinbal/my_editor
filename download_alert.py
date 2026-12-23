# SPDX-FileCopyrightText: 2026 rinbal
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The alert that offers to download what a feature needs, and does.

The app's alert (alerts.py), as an Apple alert asks before it downloads:
what is needed and how much; Not Now or Download. The download's progress
shows in the same alert, with Cancel; when it is done the alert closes and
the feature goes on. One that fails says why and offers Try Again. The
download runs on a thread of its own.

Dictation on this computer (dictation/setup.py) and LaTeX (latex/setup.py)
ask with it.
"""

from __future__ import annotations

import errno
import threading
from typing import Callable

from PySide6.QtCore import QThread, Signal
from PySide6.QtWidgets import QProgressBar

import verified_download
from alerts import CANCEL, DEFAULT, Alert, Button
from i18n import _

NOT_NOW, DOWNLOAD, INSTALLED = "not now", "download", "installed"


class _Installer(QThread):
    progress = Signal(int, int)
    failed = Signal(str)

    def __init__(self, install: Callable, not_as_published: str, parent=None) -> None:
        super().__init__(parent)
        self._install = install
        self._not_as_published = not_as_published
        self.cancel = threading.Event()

    def run(self) -> None:
        try:
            self._install(progress=self.progress.emit, cancel=self.cancel)
        except verified_download.Cancelled:
            pass
        except verified_download.DownloadError:
            self.failed.emit(self._not_as_published)
        except OSError as problem:
            # (One of the disk names a file, or is out of room.)
            self.failed.emit(
                _("The download couldn’t be put in its place: {reason}").format(
                    reason=problem.strerror)
                if problem.filename or problem.errno == errno.ENOSPC else
                _("The download didn’t finish. Check the internet connection and try again."))


class DownloadAlert(Alert):
    """Asks with ``title`` and ``message``, says ``downloading`` while it
    runs ``install(progress=, cancel=)``, and ``not_as_published`` when what
    came was not what its makers published. Its value: INSTALLED, or
    NOT_NOW."""

    def __init__(self, parent, *, title: str, message: str, downloading: str,
                 not_as_published: str, install: Callable):
        self._not_now, self._download = _("Not Now"), _("Download")
        super().__init__(parent, title=title, message=message,
                         buttons=(Button(self._not_now, NOT_NOW, CANCEL),
                                  Button(self._download, DOWNLOAD, DEFAULT)))
        self._downloading = downloading
        self._not_as_published = not_as_published
        self._install = install
        self._installer = None
        self.progress = QProgressBar(self)
        self.progress.setAccessibleName(_("Download progress"))
        self.progress.setTextVisible(False)
        self.progress.hide()
        layout = self.layout()
        layout.insertWidget(layout.indexOf(self.button_row) - 1, self.progress)

    def _choose(self, value) -> None:
        if value == DOWNLOAD:
            self._start()
        elif self._installer is not None:
            self._installer.cancel.set()      # it ends, and closes the alert (_ended)
        else:
            super()._choose(value)

    def reject(self) -> None:
        # Escape, and closing the alert, cancel a download under way.
        if self._installer is not None:
            self._installer.cancel.set()
        else:
            super().reject()

    def _start(self) -> None:
        self.message_label.setText(self._downloading)
        self.progress.setRange(0, 0)               # until the size is known
        self.progress.show()
        self.buttons[self._download].setEnabled(False)
        self.buttons[self._not_now].setText(_("Cancel"))
        self._failure = ""
        self._installer = _Installer(self._install, self._not_as_published, self)
        self._installer.progress.connect(self._advanced)
        self._installer.failed.connect(self._failed)
        self._installer.finished.connect(self._ended)
        self._installer.start()

    def _advanced(self, done: int, total: int) -> None:
        self.progress.setRange(0, max(0, total))   # (0: how long is not known)
        self.progress.setValue(done)

    def _failed(self, why: str) -> None:
        self._failure = why

    def _ended(self) -> None:
        installer, self._installer = self._installer, None
        if installer.cancel.is_set():
            super()._choose(NOT_NOW)
        elif self._failure:
            self.message_label.setText(self._failure)
            self.progress.hide()
            self.buttons[self._download].setText(_("Try Again"))
            self.buttons[self._download].setEnabled(True)
            self.buttons[self._not_now].setText(self._not_now)
        else:
            super()._choose(INSTALLED)
