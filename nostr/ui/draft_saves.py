# SPDX-FileCopyrightText: 2026 rinbal
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The drafts being saved, for whatever must not lose one meanwhile.

Saving a draft takes a while: its pictures go up, the key app is asked, a
relay keeps it. The text can be changed, its tab closed and MyEditor quit
in between, so a save that has begun is not a text that is saved. This
knows which are under way, from the moment the person saves
(MainWindow._save_in_the_account) until a relay kept the draft or the
person was told that none did:

- :meth:`DraftSaves.once_more`: Save again meanwhile. What was typed since
  goes too, once the first is over.
- :meth:`DraftSaves.then`: what follows it, such as closing the tab.
- :meth:`DraftSaves.wait`: quitting waits for it, saying so, and can be
  told not to: the text is kept on this computer then, as after a crash
  (recovery.py).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Dict, Iterable, List

from PySide6.QtCore import QEventLoop, QObject, QTimer, Signal
from PySide6.QtWidgets import QProgressBar

import alerts
from i18n import _, ngettext

from ..draft_files import DRAFT_FILES, DraftFile

# A draft saved within this time is waited for without a word: an alert
# that comes and goes at once can't be read (Apple's progress pattern).
_QUIET_MS = 1_000


@dataclass
class _Save:
    quiet: bool = False         # nobody asked for it, and nobody hears of it
    again: bool = False         # Save was pressed again since


class DraftSaves(QObject):
    """``save(ed)`` saves the draft of ``ed`` (once_more)."""

    # A document's save is over: the editor, and whether it is saved now.
    ended = Signal(object, bool)

    def __init__(self, window, save: Callable[[object], None]) -> None:
        super().__init__(window)
        self._window, self._save = window, save
        self._saves: Dict[object, _Save] = {}
        self._then: Dict[object, Callable[[bool], None]] = {}
        self._left: set = set()

    # -- one save ----------------------------------------------------------------

    def begin(self, ed, *, quiet: bool = False) -> None:
        if not self.is_going(ed):
            self._saves[ed] = _Save(quiet=quiet)

    def end(self, ed, saved: bool) -> None:
        """The save of ``ed`` is over: a relay kept the draft, or it is not
        saved and the person knows (a quiet one says nothing)."""
        if (ed, True) in self._window._upload_waits:
            return                              # another save of it goes on
        save = self._saves.pop(ed, None)
        if save is None:
            return
        if save.again and (ed.document().isModified() if saved else save.quiet):
            waiting = self._saves[ed] = _Save()
            self._save(ed)
            if self._saves.get(ed) is not waiting:
                return                          # begun anew, or over already
            del self._saves[ed]                 # nothing was begun, and why was said
            saved = False
        then = self._then.pop(ed, None)
        if then is not None:
            then(saved)
        self.ended.emit(ed, saved)

    def drop(self, ed) -> None:
        """The tab of ``ed`` goes, and what is left of its save with it."""
        self._then.pop(ed, None)
        if self._saves.pop(ed, None) is not None:
            self.ended.emit(ed, False)

    def is_going(self, ed) -> bool:
        window = self._window
        return ed in self._saves and (window._is_stash_in_flight_for(ed)
                                      or (ed, True) in window._upload_waits)

    def covers(self, ed) -> bool:
        """Whether the save under way takes along all there is in ``ed``:
        nothing was changed since its text was taken, or that follows."""
        if not self.is_going(ed):
            return False
        save = self._saves[ed]
        return save.again or not save.quiet and not (
            self._window._is_stash_in_flight_for(ed) and self.changed_since(ed))

    def changed_since(self, ed) -> bool:
        """Whether ``ed`` was changed after its text was last taken to be
        saved (MainWindow._save_draft)."""
        taken = getattr(ed, "_saving", None)
        return taken is None or taken[1:] != (ed.document().revision(),
                                              self._window._article_details_of(ed))

    def files(self) -> List[DraftFile]:
        """The encrypted files the drafts being saved name."""
        return [file for ed in self._saves if getattr(ed, "_saving", None) is not None
                for file in ed._saving[0].get(DRAFT_FILES, {}).values()]

    # -- what waits for one --------------------------------------------------------

    def once_more(self, ed) -> None:
        self._saves[ed].again = True

    def then(self, ed, follows: Callable[[bool], None]) -> None:
        """``follows(saved)`` once the save of ``ed`` is over."""
        self._then[ed] = follows

    def is_followed(self, ed) -> bool:
        return ed in self._then

    def wait(self, editors: Iterable[object], *, leave: bool = False) -> bool:
        """Whether the drafts of ``editors`` are saved, waited for while they
        are on their way: False when one was not, or the person went back.
        With ``leave`` they may also go on without waiting (True): their
        text is kept for the next start then (:meth:`was_left`)."""
        self._left.clear()
        waiting = [ed for ed in editors if self.is_going(ed)]
        lost: list = []
        shown: list = []
        quiet = QEventLoop()

        def over(ed, saved: bool) -> None:
            if ed in waiting:
                waiting.remove(ed)
                if not saved:
                    lost.append(ed)
                if lost or not waiting:
                    quiet.quit()
                    for alert in shown:
                        alert.accept()
        self.ended.connect(over)
        try:
            if waiting:
                QTimer.singleShot(_QUIET_MS, quiet, quiet.quit)
                quiet.exec(QEventLoop.ProcessEventsFlag.ExcludeUserInputEvents)
            if waiting and not lost:
                kept = leave and all([ed._backup.write_now() for ed in waiting])
                shown.append(WaitingAlert(self._window, len(waiting), leave=leave, kept=kept))
                if shown[0].run() == LEAVE and waiting:
                    self._left.update(waiting)
                    return True
        finally:
            self.ended.disconnect(over)
        return not waiting and not lost

    def was_left(self, ed) -> bool:
        """Whether MyEditor quits without waiting for the draft of ``ed``."""
        return ed in self._left


LEAVE = "leave"


class WaitingAlert(alerts.Alert):
    """Says that drafts are being saved, and goes by itself once they are."""

    def __init__(self, parent, count: int, *, leave: bool, kept: bool) -> None:
        buttons = [alerts.Button(_("Cancel"), None, alerts.DEFAULT)]
        words = [_("This can take a moment.")]
        if leave:
            words = [ngettext("MyEditor quits by itself once it is saved.",
                              "MyEditor quits by itself once they are saved.", count),
                     _("If you quit now, your text is back the next time you open MyEditor.")
                     if kept else _("If you quit now, your latest changes are lost.")]
            buttons.insert(0, alerts.Button(_("Quit Anyway"), LEAVE,
                                            alerts.NORMAL if kept else alerts.DESTRUCTIVE))
        super().__init__(
            parent, nostr=True, buttons=buttons, message=" ".join(words),
            title=ngettext("Saving your draft…", "Saving {count} drafts…", count).format(
                count=count))
        progress = QProgressBar(self)
        progress.setRange(0, 0)                 # how long it takes, nobody can say
        progress.setTextVisible(False)
        progress.setFixedHeight(6)
        progress.setAccessibleName(self.title_label.text())
        layout = self.layout()
        layout.insertWidget(layout.indexOf(self.message_label) + 1, progress)
