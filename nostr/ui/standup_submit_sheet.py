# SPDX-FileCopyrightText: 2026 rinbal
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Submit to a Publication: a sheet on the document's window that hands
the article to a STANDUP publication, end to end encrypted (plan 10.2;
the prototype MyEditor_Einreichen_Prototyp).

    ┌──────────────┐  An:                 [21] Einundzwanzig Magazin  ▾
    │   [ cover ]  │                      Verlangt Titel … · höchstens 3 …
    │ Ein Jahr mit │  Veröffentlicht von: (•) mir  ( ) der Publikation
    │ Artikel ·    │  Rechte:             [ ] Ich habe die Rechte an Text …
    │ 1 Bild       │                      ▸ Nachricht an die Redaktion
    └──────────────┘
    [lock] Inhalt Ende-zu-Ende verschlüsselt. Den Titel sieht der Server.  Details ▸
    Einreichen als (J) Jana Roth ▾             [Abbrechen] [Einreichen]

It is built from the parts of Publish as Article (publish_sheet.py) and
looks the same, but is separate from it: submitting is private and can
be taken back, publishing is public.

**An** lists the publications open for submissions, the ones submitted
to before first, each with its logo (its profile picture, or a monogram),
and the rules of the chosen one under it; one that takes no articles is
dimmed with the reason. **Veröffentlicht von** is a choice when the
publication lets the writer choose, and says "der Publikation" when the
publication publishes; under it, who does what, as the guest post page
says it. The rights show only when it asks for them. A profile known to
have no name (read from the relays, or an account made here) gets one
quiet line under the fields, with Edit Profile… beside it (G15e): read
again as the account changes and when the sheet is in front again.
**Einreichen** is the default button, dimmed only by a blocker, whose
reason is said above it (drafting.blockers, the Redaktion's key not
confirmed, the server's address not known yet: "kommt vom Verein").

The publications' logos and rules are :mod:`.standup_publications`'s,
the lock line and its Details :mod:`.standup_privacy`'s.

Einreichen turns the sheet into the handoff (standup_handoff.py), which
shows the submission's progress and forwards the person's choices; the
steps themselves are the table's (nostr/standup/submitting.py). Escape
is Abbrechen while the submission can still be taken back; Im
Hintergrund fortsetzen, or Escape once the request is on its way,
closes the sheet and lets it go on in the background
(StandupWriter.in_background).

The sheet is as tall as what it shows needs, as much as its window has
(it grows when the note or the privacy lines open), and in a narrow
window the card goes under the fields, as in Publish as Article. The
note grows with what is written; Return starts a new line in it and
Command-Return submits. What was typed and not sent (a failure, a
cancel) is there again when the sheet opens for the text
(StandupWriter.typed).

One dialog: its form, the round it asks, its blockers and the handoff
share its state, so the module is a little longer than most.
"""

from __future__ import annotations

import html
import time
from dataclasses import replace
from typing import Callable, List, Optional, Sequence

import shiboken6
from PySide6.QtCore import QCoreApplication, QEvent, QSize, Qt, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QBoxLayout, QButtonGroup, QCheckBox, QDialog, QDialogButtonBox, QFormLayout, QHBoxLayout,
    QLabel, QPlainTextEdit, QPushButton, QRadioButton, QStackedWidget, QToolButton,
    QVBoxLayout, QWidget,
)

from alerts import answer_return_as_the_system_does
from i18n import _

from ..avatar_store import AvatarStore
from ..profiles import Profile, ProfileStore
from ..signer_limits import signable, through_signer_app
from ..standup import drafting, formats, words
from ..standup.drafting import ArticleDraft, Choice
from ..standup.errors import Code, cause_words
from ..standup.submitting import MessageStatus, Phase
from ..standup.trust import KEY_NOT_CONFIRMED, Destination
from ..standup.words import LIST_NOT_SAVED, WAITING_FOR_SIGNER
from . import appearance
from .publish_article_dialog import LABEL_ALIGNMENT, ArticleCard, form_label, form_layout
from .publish_sheet import (
    AccountRow, BottomRow, StatusLine, fit_margins, fit_to_window, grow_with_text, make_sheet,
    scroll_area, sheet_stylesheet,
)
from .standup_handoff import HandoffView
from .standup_waits import limit_words, server_limit_words
from .standup_ways_out import WaysOut
from .standup_privacy import PrivacyBox, privacy_words
from .standup_publications import (
    PublicationLogos, PublicationPicker, can_choose, fill_picker, publication_logo, publish_by,
    recent_first, rules_words,
)
from .standup_submit import RoundAnswer, StandupWriter, SubmissionRun, Typed

_WIDTH = 780
# The sheet's least height while its window has it: the handoff's room,
# so the sheet keeps its size when Submit turns it into the handoff.
_HEIGHT = 460
_LOGO = 20
# The note: three lines to begin with, growing with what is written.
_NOTE_LINES = (3, 8)


def _now() -> float:
    return time.time()


class SubmitSheet(QDialog):
    """See the module docstring. ``submitted(d)`` when the work goes to a
    publication under ``d``: the tab keeps it as its identifier.
    ``view_submission(sid)`` when Einreichung ansehen is chosen once it
    is in."""

    submitted = Signal(str)
    view_submission = Signal(str)

    def __init__(self, *, writer: StandupWriter, draft: ArticleDraft, cover: QPixmap,
                 byline: str, private_names: Sequence[str], profile: Profile,
                 store: ProfileStore, avatars: AvatarStore,
                 logos: PublicationLogos, is_dark: bool,
                 public_pictures: int = 0, pictures: int = 0,
                 edit_profile: Optional[Callable[[], None]] = None,
                 parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(_("Send to an Editorial Team"))
        make_sheet(self)
        self.setMinimumSize(420, 320)
        self._writer = writer
        self._draft = draft
        self._cover = cover
        self._byline = byline
        self._private_names = list(private_names)
        # Pictures that are public links already: they stay public.
        self._public_pictures = max(0, int(public_pictures))
        # How many pictures the article shows: one of its facts while it
        # is delivered (0: not said).
        self._pictures = max(0, int(pictures))
        self._store = store
        self._avatars = avatars             # the people's (the account row)
        self._logos = logos                 # the publications', by address (12.9)
        self._is_dark = is_dark
        self._edit_profile = edit_profile           # Edit Profile for the account in use
        self._destinations: List[Destination] = []
        # The round this text would go in at the chosen publication, as
        # StandupWriter.round_for answered: None while asking.
        self._round: Optional[RoundAnswer] = None
        self._asked_for: object = None
        # Every request this sheet sends is answered through _answer: it
        # counts only while the sheet is open on the account it asked for.
        self._generation = 0
        self._operator = ""
        self._load_problem = ""
        # The publications could not be loaded: Try Again loads them.
        self._load_failed = False
        # A limit of the server met by loading them: Try Again is dimmed
        # until then (contract 15, RG-M2r2a 5), as for the round's lookups.
        self._load_limited = False
        self._load_retry_at: Optional[float] = None
        self._load_cause = ""                   # its sentence, by its cause
        # What the account's signer connection carries is known (or could
        # not be learned): the message's seal is measured by it.
        self._bound_known = False
        self._sized = False                     # its window gave it a size
        self.run: Optional[SubmissionRun] = None
        # What was typed for this text and not sent, the last time the
        # sheet was open for it (StandupWriter.typed): the note is there
        # again, and its publication is chosen again once they are listed.
        kept = writer.typed.get((profile.user_pubkey, draft.d), Typed())
        self._kept_publication = kept.publication
        self._picked_by_hand = False
        self._account_gone = False                  # let go while the sheet was open
        self._build(profile)
        if kept.note:
            self.message.setPlainText(kept.note)
            self.message_toggle.setChecked(True)    # shown: nothing is sent unseen
        logos.changed.connect(self._on_logo)
        writer.stopped.connect(self._on_account_stopped)
        running = writer.running(profile, draft.d)
        if running is not None:
            # One run per work: the one on its way is shown, not a second.
            self._show_run(running)
        else:
            self._load()
        self._fit()

    # -- the sheet -----------------------------------------------------------

    def _build(self, profile: Profile) -> None:
        self.setStyleSheet(sheet_stylesheet(self._is_dark))
        appearance.surface(self, self._is_dark)
        appearance.bind(self)
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 14)
        root.setSpacing(10)
        self.heading = QLabel(_("Send to an Editorial Team"))
        self.heading.setObjectName("title")
        root.addWidget(self.heading)
        self._pages = QStackedWidget()
        # While the article is delivered, the headline under the column is
        # the title of the moment: the form's heading leaves.
        self._pages.currentChanged.connect(lambda page: self.heading.setVisible(page != 1))
        root.addWidget(self._pages, 1)
        self._pages.addWidget(self._form_page(profile))
        self.handoff = HandoffView(is_dark=self._is_dark)
        self.handoff.cancel_requested.connect(self._cancel_run)
        self.handoff.retry_requested.connect(lambda: self.run and self.run.retry())
        self.handoff.retry_message_requested.connect(lambda: self.run and self.run.retry_message())
        self.handoff.close_requested.connect(self.accept)
        self.handoff.background_requested.connect(self.accept)
        self.handoff.view_requested.connect(self._view)
        handoff_page = QWidget()
        column = QVBoxLayout(handoff_page)
        column.setContentsMargins(0, 0, 0, 0)
        # In a window too low for it the column is drawn smaller, and what
        # is left over scrolls, as the form does: its words are never
        # painted over the column, and the buttons always show whole.
        column.addWidget(self.handoff.scrolling(), 1)
        column.addWidget(self.handoff.buttons)
        self._pages.addWidget(handoff_page)
        answer_return_as_the_system_does(self.findChildren(QPushButton))

    def _form_page(self, profile: Profile) -> QWidget:
        page = QWidget()
        column = QVBoxLayout(page)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(10)
        content = QWidget()
        inner = QVBoxLayout(content)
        inner.setContentsMargins(0, 0, 4, 0)
        inner.setSpacing(12)
        # The card beside the fields, or under them in a narrow window
        # (_arrange), as in Publish as Article.
        columns = self._columns = QBoxLayout(QBoxLayout.Direction.LeftToRight)
        columns.setSpacing(20)
        self.card = ArticleCard(self._is_dark)
        self.card.show_article(self._draft.title, self._draft.summary, self._cover,
                               self._byline)
        columns.addWidget(self.card, 0, Qt.AlignmentFlag.AlignTop)
        # The fields keep their own height: room the card leaves beside it
        # stays under them, never between them.
        fields = QVBoxLayout()
        fields.addLayout(self._build_form())
        fields.addStretch(1)
        columns.addLayout(fields, 1)
        inner.addLayout(columns)
        self.no_name = QWidget()
        no_name = QHBoxLayout(self.no_name)
        no_name.setContentsMargins(0, 0, 0, 0)
        hint = self._hint()
        hint.setText(_("Your profile has no name yet. Add one so others see who wrote it."))
        no_name.addWidget(hint, 1)
        self.edit_profile = QPushButton(_("Edit Profile…"))
        self.edit_profile.setAutoDefault(False)     # Submit stays the one default
        self.edit_profile.clicked.connect(lambda: self._edit_profile and self._edit_profile())
        no_name.addWidget(self.edit_profile, 0, Qt.AlignmentFlag.AlignTop)
        self.no_name.hide()
        inner.addWidget(self.no_name)
        self.privacy = PrivacyBox(self.privacy_words, is_dark=self._is_dark)
        self.privacy_toggle, self.privacy_lines = self.privacy.toggle, self.privacy.lines
        self.privacy_toggle.toggled.connect(lambda _shown: self._grow())
        inner.addWidget(self.privacy)
        inner.addStretch(1)
        self._scroll = scroll_area(content)
        column.addWidget(self._scroll, 1)
        self.status = StatusLine(self._is_dark)
        column.addWidget(self.status)
        self.account = AccountRow(profile, self._store, self._avatars, is_dark=self._is_dark,
                                  label=_("Submitting as"), accessible=_("Submitting as {name}"))
        # Another account submits: its publications, its list, its round.
        self.account.switched.connect(lambda _profile: self._load())
        buttons = QDialogButtonBox()
        self.cancel_button = buttons.addButton(QDialogButtonBox.StandardButton.Cancel)
        self.submit_button = buttons.addButton(_("Submit"),
                                               QDialogButtonBox.ButtonRole.AcceptRole)
        self.submit_button.setDefault(True)
        self.cancel_button.clicked.connect(self.reject)
        self.submit_button.clicked.connect(self._on_submit)
        column.addWidget(BottomRow(self.account, buttons))
        return page

    def _build_form(self):
        form = form_layout()
        self._labels: List[QLabel] = []
        self._fields: List[QWidget] = []

        def row(label: str, buddy: Optional[QWidget], field: QWidget) -> int:
            # Kept here: the form's own items are never wrapped (Python
            # would hold items the form deletes).
            if label:
                self._labels.append(form_label(label, buddy))
                form.addRow(self._labels[-1], field)
            else:
                form.addRow("", field)
            self._fields.append(field)
            return form.rowCount() - 1

        self.picker = PublicationPicker()
        self.picker.setAccessibleName(_("Publication"))
        self.picker.setIconSize(QSize(_LOGO, _LOGO))
        self.picker.currentIndexChanged.connect(self._on_picked)
        self.picker.activated.connect(lambda _index: setattr(self, "_picked_by_hand", True))
        self.rules = self._hint()
        # Every answer that leaves the sheet waiting has its way out
        # (lesson 12), and an earlier try not sent its Discard.
        self.ways_out = WaysOut(self._hint(), now=lambda: _now())
        self.ways_out.retry_requested.connect(self._try_again)
        self.ways_out.discard_requested.connect(self._on_discard)
        self.ways_out.wait_over.connect(lambda: self._refresh(quietly=True))  # RG-M2r3 14
        self.retry_load, self.unsent = self.ways_out.retry, self.ways_out.unsent
        self.discard_button, self._wait = self.ways_out.discard, self.ways_out.timer
        to = QWidget()
        to_column = QVBoxLayout(to)
        to_column.setContentsMargins(0, 0, 0, 0)
        to_column.setSpacing(4)
        to_column.addWidget(self.picker)
        to_column.addWidget(self.rules)
        to_column.addWidget(self.ways_out)
        row(_("To:"), self.picker, to)

        self.by_me = QRadioButton(_("me"))
        self.by_publication = QRadioButton(_("the publication"))
        self.by_me.setChecked(True)
        group = QButtonGroup(self)
        for button in (self.by_me, self.by_publication):
            group.addButton(button)
            button.toggled.connect(self._show_by_hint)
        # Where the publication publishes, the row says so in words: there
        # is nothing to choose (G15b).
        self.by_fixed = QLabel(_("the publication"))
        self.by_hint = self._hint()
        # The publication's name stands out (R1): bold, the name escaped.
        self.by_hint.setTextFormat(Qt.TextFormat.RichText)
        by = QWidget()
        by_column = QVBoxLayout(by)
        by_column.setContentsMargins(0, 0, 0, 0)
        by_column.setSpacing(4)
        radios = QHBoxLayout()
        radios.addWidget(self.by_me)
        radios.addWidget(self.by_publication)
        radios.addWidget(self.by_fixed)
        radios.addStretch(1)
        by_column.addLayout(radios)
        by_column.addWidget(self.by_hint)
        self._by_row = row(_("Published by:"), self.by_me, by)
        self._by_label = self._labels[-1]

        self.rights = QCheckBox(_("I have the rights to the text and the pictures."))
        self.rights.toggled.connect(self._refresh)
        self._rights_row = row(_("Rights:"), self.rights, self.rights)

        self.message_toggle = QToolButton()
        self.message_toggle.setObjectName("disclosure")
        self.message_toggle.setCheckable(True)
        self.message_toggle.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.message_toggle.setText(_("Message to the Editorial Team"))
        self.message_toggle.setArrowType(Qt.ArrowType.RightArrow)
        self.message_toggle.toggled.connect(self._show_message)
        # Opened by hand, the note takes the focus: it is what was asked for.
        self.message_toggle.clicked.connect(
            lambda shown: self.message.setFocus() if shown else None)
        self.message = QPlainTextEdit()
        self.message.setPlaceholderText(_("Optional. For example, why the text suits you."))
        self.message.setAccessibleName(_("Message to the Editorial Team"))
        # Tab goes on to the next field, as in the app's other notes; it
        # stayed in this one, as a tab in the text.
        self.message.setTabChangesFocus(True)
        self.message.textChanged.connect(self._fit_note)
        self.message.textChanged.connect(self._refresh)
        self.message.installEventFilter(self)       # Command-Return submits from it
        self.message.hide()
        message = QWidget()
        message_column = QVBoxLayout(message)
        message_column.setContentsMargins(0, 0, 0, 0)
        message_column.setSpacing(6)
        message_column.addWidget(self.message_toggle, 0, Qt.AlignmentFlag.AlignLeft)
        message_column.addWidget(self.message)
        row("", None, message)
        self._form = form
        return form

    def _on_discard(self) -> None:
        """Verwerfen: the earlier try the server has no receipt for taken
        off the list (a keyed tombstone, contract 13)."""
        entry = self._round.unsent if self._round is not None else None
        if entry is None:
            return
        self.discard_button.setEnabled(False)

        def done(stored: bool) -> None:
            self.discard_button.setEnabled(True)
            if stored:
                self._on_picked(self.picker.currentIndex())     # ask again
            else:
                # Said once, Discard there to try again (lessons 36).
                self.status.say(_(LIST_NOT_SAVED), title=_(words.NOT_DISCARDED))

        self._writer.discard(self.account.profile(), entry, self._answer(done))

    @staticmethod
    def _hint() -> QLabel:
        label = QLabel()
        label.setObjectName("help")
        label.setWordWrap(True)
        label.setTextFormat(Qt.TextFormat.PlainText)
        return label

    def _wanted_height(self, width: int) -> int:
        """The sheet's height at ``width`` with everything shown that is
        shown now (the note, the privacy lines, a blocker's words)."""
        # A part that just showed inside a box of its own (the privacy
        # lines, the note) tells the page by a posted request: taken now,
        # so it counts.
        QCoreApplication.sendPostedEvents(None, QEvent.Type.LayoutRequest.value)
        content = self._scroll.widget()
        content.layout().activate()
        self.layout().activate()
        margins = self.layout().contentsMargins()
        # At the width a scroll bar leaves: with one showing the words
        # wrap sooner, and measured without it the sheet stayed a few
        # points short and kept the bar.
        inner = (width - margins.left() - margins.right()
                 - self._scroll.verticalScrollBar().sizeHint().width())
        needed = (content.heightForWidth(inner) if content.hasHeightForWidth()
                  else content.sizeHint().height())
        form = self._pages.widget(0)
        around = (self.sizeHint().height() - self._pages.sizeHint().height()
                  + form.sizeHint().height() - self._scroll.sizeHint().height())
        return max(_HEIGHT, around + needed + 8)

    def _fit(self) -> None:
        """As tall as what it shows needs, as much as its window has (it
        scrolls only in a window too low for it): grown when the note or
        the privacy lines open, never made smaller under the pointer. As
        Publish as Article does it."""
        shown = self.isVisible()
        width = self._width()
        fit_to_window(self, QSize(width, max(self.height() if shown else 0,
                                             self._wanted_height(width))))

    def _width(self) -> int:
        """The sheet's width: the one it asks for until its window gave
        it one."""
        return self.width() if self._sized else _WIDTH

    def _grow(self) -> None:
        """Room for what just showed, once the sheet is open."""
        if self.isVisible():
            self._fit()

    def showEvent(self, event) -> None:  # noqa: N802, Qt's name
        super().showEvent(event)
        self._fit()                                 # at the width its window gave it

    def resizeEvent(self, event) -> None:  # noqa: N802, Qt's name
        super().resizeEvent(event)
        self._sized = True
        fit_margins(self)
        self._arrange()
        self._fit_note()                            # other width, other lines

    def _arrange(self) -> None:
        """The card beside the fields while the rows shown have their room
        (a publication that asks for more shows more), else under them;
        narrower still, each label above its field. As Publish as Article
        does it: nothing is ever wider than the sheet."""
        margins = self.layout().contentsMargins()
        room = (self._width() - margins.left() - margins.right()
                - self._scroll.verticalScrollBar().sizeHint().width()
                - self._scroll.widget().layout().contentsMargins().right())
        shown = [field for field in self._fields if not field.isHidden()]
        fields = max((field.minimumSizeHint().width() for field in shown), default=0)
        labels = max((label.sizeHint().width() for label in self._labels
                      if not label.isHidden()), default=0)
        form = labels + self._form.horizontalSpacing() + fields
        beside = room >= self.card.width() + self._columns.spacing() + form
        self._columns.setDirection(QBoxLayout.Direction.LeftToRight if beside
                                   else QBoxLayout.Direction.BottomToTop)
        wrap = room < form
        self._form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapAllRows if wrap
                                    else QFormLayout.RowWrapPolicy.DontWrapRows)
        for label in self._labels:
            label.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop if wrap
                               else LABEL_ALIGNMENT)

    # -- the publications ----------------------------------------------------

    def _answer(self, handler: Callable) -> Callable:
        """``handler`` for an answer to a request sent now: dropped once
        the sheet closed (or is gone) or shows another account."""
        generation = self._generation

        def answer(*args) -> None:
            if shiboken6.isValid(self) and self._generation == generation:
                handler(*args)

        return answer

    def _show_no_name(self) -> None:
        """The line for a profile without a name, only where that is known:
        a profile never read has no name yet only here (S9)."""
        pubkey = self.account.profile().user_pubkey
        profile = self._store.get(pubkey) or self.account.profile()
        known = profile.metadata_cached_at > 0 or profile.setup_pending
        shown = (self._edit_profile is not None and known
                 and not profile.display_name.strip())
        if shown == self.no_name.isHidden():
            self.no_name.setVisible(shown)
            self._grow()

    def profile_updated(self, _profile=None) -> None:
        """A profile was read anew (the name saved in Edit Profile… comes
        in after its window closed): the line follows it."""
        self._show_no_name()

    def changeEvent(self, event) -> None:  # noqa: N802, Qt's name
        """In front again (after Edit Profile…): a name given there takes
        the line away."""
        super().changeEvent(event)
        if event.type() == QEvent.Type.ActivationChange and self.isActiveWindow():
            self._show_no_name()

    def _load(self) -> None:
        self._show_no_name()                        # the account's, as it is now
        self._generation += 1                       # the account asked for now
        self._load_failed = self._load_limited = False
        self._load_problem = ""
        self._load_retry_at = None
        if not self._writer.server:
            self._show_destinations([], _("The server’s address comes from the association."))
            return
        self._show_destinations([], "", loading=True)
        profile = self.account.profile()
        self._bound_known = False
        self._writer.signer_bound(profile, self._answer(self._on_bound))
        self._writer.instance(profile, self._answer(self._on_instance))
        self._writer.destinations(profile, self._answer(self._on_destinations),
                                  self._answer(self._on_load_failed))

    def _on_bound(self) -> None:
        self._bound_known = True
        self._refresh()

    def _on_instance(self, operator: str) -> None:
        self._operator = operator
        self.privacy.refresh()

    def _on_destinations(self, destinations: List[Destination], used: Sequence[str]) -> None:
        # Those that cannot be chosen are still listed, dimmed with why.
        none = not any(can_choose(d) for d in destinations)
        listed = {d.address for d in destinations}
        self._show_destinations(recent_first(destinations, used),
                                _("No publication takes submissions right now.") if none else "",
                                recent=any(address in listed for address in used))

    def _on_load_failed(self, error) -> None:
        # A limit: asked again at once, it meets the same one (contract 15).
        limited = getattr(error, "code", None) == Code.RATE_LIMITED
        self._load_failed, self._load_limited = True, limited
        self._load_cause = cause_words(getattr(error, "code", ""))
        wait = error.retry_after if limited else None
        self._load_retry_at = _now() + wait if wait else None
        self._show_destinations([], "")

    def _try_again(self) -> None:
        """The publications loaded again, or the round asked again (the
        list of submissions read again first when it could not tell);
        never while a limit's wait is not over."""
        if self.ways_out.waiting():
            return
        if self._load_failed:
            self._load()
            return
        if self._round is not None and self._round.from_list:
            self._writer.reload(self.account.profile())
        self._on_picked(self.picker.currentIndex())

    def _show_destinations(self, destinations: List[Destination], problem: str, *,
                           loading: bool = False, recent: bool = False) -> None:
        self._destinations = destinations
        self._load_problem = problem
        fill_picker(self.picker, destinations, loading=loading, logo_for=self._logo_for,
                    request_logo=lambda d: self._logos.request(d.server, d.address, d.avatar),
                    recent_first=recent)
        # The one chosen for this text the last time, where it is still
        # offered: never another by oversight after a failure. Once.
        kept = next((i for i, d in enumerate(destinations)
                     if d.address == self._kept_publication and can_choose(d)), -1)
        if kept >= 0:
            self._kept_publication = ""
            self.picker.blockSignals(True)
            self.picker.setCurrentIndex(kept)
            self.picker.blockSignals(False)
        self._on_picked(self.picker.currentIndex())

    def _logo_for(self, destination: Destination, size: int = _LOGO) -> QPixmap:
        pubkey = formats.parse_address(destination.address)[0]
        return publication_logo(destination.name, pubkey, self._logos.get(destination.address),
                                size)

    def _on_logo(self, address: str) -> None:
        for index, destination in enumerate(self._destinations):
            if destination.address == address:
                self.picker.setItemIcon(index, self._logo_for(destination))

    def destination(self) -> Optional[Destination]:
        index = self.picker.currentIndex()
        return self._destinations[index] if 0 <= index < len(self._destinations) else None

    def _on_picked(self, _index: int) -> None:
        destination = self.destination()
        rules = destination.key.rules if destination is not None and destination.key else {}
        self.rules.setText(rules_words(rules) if destination is not None else "")
        self.rules.setVisible(bool(self.rules.text()))
        by = publish_by(destination) if destination is not None else ""
        self._form.setRowVisible(self._by_row, by in ("both", "publication"))
        for button in (self.by_me, self.by_publication):
            button.setVisible(by == "both")
        self.by_fixed.setVisible(by == "publication")
        # VoiceOver reads "Published by:" with what shows beside it.
        self._by_label.setBuddy(self.by_fixed if by == "publication" else self.by_me)
        self._form.setRowVisible(self._rights_row, bool(rules.get("rights_required")))
        self._arrange()                             # other rows, other room
        self._grow()
        self._show_by_hint()
        self.privacy.refresh()
        self._round = None
        asked = self._asked_for = object()          # only the newest question counts
        if destination is not None and destination.usable:
            self._writer.round_for(
                self.account.profile(), destination.address, self._draft.d,
                self._answer(lambda answer: self._on_round(asked, answer)))
        self._refresh()

    def _on_round(self, asked: object, answer: RoundAnswer) -> None:
        if asked is self._asked_for:
            self._round = answer
            self._refresh()

    # -- what the person chooses ---------------------------------------------

    def _show_by_hint(self, *_args) -> None:
        """Who publishes, in the words of the guest post page (R3)."""
        choice = self.choice()
        name = f"<b>{html.escape(choice.name)}</b>" if choice is not None else ""
        self.by_hint.setText(
            _("{publication} publishes it under your name. Before that, you briefly confirm "
              "your share of the zaps.").format(publication=name)
            if choice is not None and choice.signer == "publication"
            else _("After acceptance you publish it yourself, and {publication} shows it on "
                   "its own page.").format(publication=name))

    def _show_message(self, shown: bool) -> None:
        self.message_toggle.setArrowType(Qt.ArrowType.DownArrow if shown
                                         else Qt.ArrowType.RightArrow)
        had_focus = self.message.hasFocus()
        self.message.setVisible(shown)
        if not shown and had_focus:
            self.message_toggle.setFocus()          # never left on the hidden field
        self._fit_note()
        self._grow()

    def _fit_note(self) -> None:
        """The note as tall as what is written in it, and the sheet with it."""
        if self.message.isHidden():
            return
        before = self.message.height()
        grow_with_text(self.message, least=_NOTE_LINES[0], most=_NOTE_LINES[1])
        if self.message.height() != before:
            self._grow()

    def privacy_words(self) -> List[str]:
        """The lines behind the lock, for the chosen publication."""
        destination = self.destination()
        return privacy_words(destination.name if destination is not None else "",
                             len(self._draft.pictures), self._public_pictures, self._operator)

    def choice(self) -> Optional[Choice]:
        destination = self.destination()
        if destination is None:
            return None
        by = publish_by(destination)
        signer = ("publication" if by == "publication"
                  or (by == "both" and self.by_publication.isChecked()) else "writer")
        return Choice(publication=destination.address, name=destination.name, signer=signer,
                      rights=self.rights.isChecked(), message=self.message.toPlainText())

    def blockers(self) -> List[str]:
        """Why Einreichen is dimmed, most pressing first; empty while
        there is nothing to say yet (the round is still being asked)."""
        if self._load_failed:
            # Said once, with its title; Try Again beside it (lessons 36).
            sentence = (server_limit_words(self._load_retry_at, _now()) if self._load_limited
                        else _(self._load_cause))
            return [drafting.Blocker(sentence, title=_(words.PUBLICATIONS_NOT_LOADED))]
        if self._load_problem:
            return [self._load_problem]
        destination = self.destination()
        if destination is None:
            return []
        if destination.key is None:
            return [_(KEY_NOT_CONFIRMED)]
        if not can_choose(destination):
            return [rules_words(destination.key.rules)]
        if self._round is not None and self._round.words:
            return [drafting.Blocker(self._round.words, title=_(self._round.title),
                                     error=self._round.elsewhere is None)]
        if self._round is not None and self._round.limited:
            return [drafting.Blocker(limit_words(destination.name, self._round.retry_at, _now()),
                                     title=_(words.NOT_CHECKED))]
        rules = destination.key.rules
        found = drafting.blockers(
            self._draft, writer=self.account.profile().user_pubkey,
            rights=self.rights.isChecked(), rights_required=bool(rules.get("rights_required")),
            private_names=self._private_names, message=self.message.toPlainText(),
            submitted_to=destination.name if self._round is not None
            and self._round.round is None else "",
            checklist=rules.get("checklist"), publication=destination.name,
            revision_formats=rules.get("revision_formats", [1]),
            signable=lambda unsigned: signable(self.account.profile(), unsigned))
        if not found and self.message.toPlainText().strip() and not self._bound_known:
            # The message's seal is measured over the relays of the signer
            # connection, read as the signer is got (_load): until then
            # the measure would not be the one that holds (lesson 29).
            return [_(WAITING_FOR_SIGNER)]
        return found

    def round(self) -> Optional[int]:
        """The round to submit in, once known and free."""
        return self._round.round if self._round is not None else None

    def _retry_at(self) -> Optional[float]:
        """When a limit's wait for Try Again is over (clock time), or None."""
        if self._load_failed:
            return self._load_retry_at
        return self._round.retry_at if self._round is not None and self._round.limited else None

    def _refresh(self, *_args, quietly: bool = False) -> None:
        round_ = self._round
        # A round step that met its bounds meets them again (final).
        self.ways_out.show_ways(
            retry=self._load_failed or (round_ is not None and not round_.final
                                        and (bool(round_.words) or round_.limited)),
            until=self._retry_at(), answer=round_)
        blockers = self.blockers()
        self.submit_button.setEnabled(not blockers and self.round() is not None)
        first = next(iter(blockers), "")
        first = first if isinstance(first, drafting.Blocker) else drafting.Blocker(first)
        # A total failure (with a title) in the error color, details in the tooltip (36, 27).
        said = self.status.shown
        self.status.say(first, title=first.title, error=first.error, detail=first.detail,
                        quietly=quietly)
        self.status.setAccessibleDescription(first.detail)
        if self.status.shown != said:
            self._grow()                            # its lines, above the buttons

    # -- submitting ----------------------------------------------------------

    def _on_submit(self) -> None:
        choice = self.choice()
        if choice is None or self.round() is None or self.blockers():
            return
        run = self._writer.submit(self.account.profile(), self._draft, choice, self._round)
        # Once it is in, what was typed for it is sent: nothing is kept.
        typed, key = self._writer.typed, self._typed_key()
        run.changed.connect(lambda progress: progress.phase is Phase.DONE
                            and typed.pop(key, None))
        self.submitted.emit(run.draft.d)
        self._show_run(run)
        run.start()

    def _show_run(self, run: SubmissionRun) -> None:
        """The handoff of ``run``, from where it is now."""
        self.run = run
        name, address = run.choice.name, run.choice.publication
        self.handoff.set_work(title=self._draft.title, cover=self._cover, publication=name,
                              logo=publication_logo(name, formats.parse_address(address)[0],
                                                    self._logos.get(address), 40),
                              pictures=self._pictures,
                              signer_app=through_signer_app(self.account.profile()))
        run.behind_the_sheet(None)                  # the sheet says it now
        run.changed.connect(self.handoff.show_progress)
        self._pages.setCurrentIndex(1)
        self.handoff.show_progress(run.progress)
        self.handoff.setFocus()

    def _cancel_run(self) -> None:
        if self.run is not None and self.run.progress.cancellable:
            self.reject()

    def _view(self) -> None:
        """Einreichung ansehen: the sheet closes and the detail opens."""
        sid = self.run.submitting.submission_id if self.run is not None else ""
        self.accept()
        if sid:
            self.view_submission.emit(sid)

    def set_cover(self, cover: QPixmap, thumb: Optional[dict]) -> None:
        """The cover, fetched from its web address after the sheet opened
        (submission_cover.CoverFetch): on the card, and, while nothing was
        submitted yet, as the revision's small cover."""
        self._cover = cover
        self.card.show_article(self._draft.title, self._draft.summary, cover, self._byline)
        if self.run is None:
            self._draft = replace(self._draft, thumb=thumb)
        else:
            self.handoff.set_cover(cover)

    def reject(self) -> None:  # noqa: N802, Qt's name
        """Cancel and Escape, which is Cancel (HIG): a run that may still
        be cancelled is cancelled. Once a request went out nothing is
        cancelled (the server may hold it), and the sheet closes with the
        run going on, as Continue in Background does (RG-M2b 10)."""
        if self.run is not None and self.run.progress.cancellable:
            self.run.cancel()
        super().reject()

    def _on_account_stopped(self, writer: str) -> None:
        """The account this sheet submits as was let go (sign-out, another
        account, a signer paired anew): what it shows belongs to nobody
        now, so it closes; the status bar says what stopped (RG-M2b 9).
        An account chosen in this sheet lets the previous one go too, and
        the sheet stays."""
        if self.account.profile().user_pubkey != writer:
            return
        if self.run is not None:
            self.run.changed.disconnect(self.handoff.show_progress)
            self.run = None                         # stopped, not in the background
        self._account_gone = True                   # and nothing typed is kept for it
        self.reject()

    def _typed_key(self) -> tuple:
        return self.account.profile().user_pubkey, self._draft.d

    def _remember(self) -> None:
        """What was typed and not sent stays for this text (see
        StandupWriter.typed): after a failure, a cancelled run or a
        cancelled sheet. Nothing once the work is in, and nothing where
        nothing was written or chosen."""
        run, destination = self.run, self.destination()
        # A run's own, where there is one: a sheet opened again on a run
        # shows no form, so its fields say nothing of what goes.
        note = run.choice.message if run is not None else self.message.toPlainText()
        publication = (run.choice.publication if run is not None
                       else destination.address if destination is not None
                       and self._picked_by_hand else "")
        sent = run is not None and run.progress.phase is Phase.DONE
        if sent or self._account_gone or not (note.strip() or publication):
            self._writer.typed.pop(self._typed_key(), None)
        else:
            self._writer.typed[self._typed_key()] = Typed(
                note=note if note.strip() else "", publication=publication)

    @staticmethod
    def _is_command_return(event) -> bool:
        """Command-Return on a Mac, Control-Return on Windows and Linux
        (Qt names both ControlModifier)."""
        return event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) \
            and bool(event.modifiers() & Qt.KeyboardModifier.ControlModifier)

    def eventFilter(self, watched, event) -> bool:  # noqa: N802, Qt's name
        """In the note, Command-Return is the sheet's own key: it submits,
        where Return starts a new line. Taken here, at the note, so that
        neither another command on the same key (Mark as Checked is
        Control-Return on Windows and Linux) nor a widget between the note
        and the sheet can take it first."""
        if watched is self.message and event.type() in (QEvent.Type.ShortcutOverride,
                                                        QEvent.Type.KeyPress) \
                and self._is_command_return(event):
            if event.type() == QEvent.Type.KeyPress and self.submit_button.isEnabled():
                self.submit_button.click()
            event.accept()
            return True
        return super().eventFilter(watched, event)

    def keyPressEvent(self, event) -> None:  # noqa: N802, Qt's name
        """Command-Return (Control-Return on Windows and Linux) chooses the
        default button wherever else the focus is."""
        if self._is_command_return(event):
            default = next((button for button in self.findChildren(QPushButton)
                            if button.isDefault() and button.isVisible()), None)
            if default is not None and default.isEnabled():
                default.click()
            return
        super().keyPressEvent(event)

    def done(self, result: int) -> None:  # noqa: N802, Qt's name
        self._generation += 1                       # no answer counts after this
        self._remember()
        if self.run is not None:
            self.run.changed.disconnect(self.handoff.show_progress)
            if self.run.progress.message is MessageStatus.FAILED:
                self.run.let_go()                   # Send Again was there
            self._writer.in_background(self.run)
        super().done(result)

    def apply_theme(self, is_dark: bool) -> None:
        self._is_dark = is_dark
        self.setStyleSheet(sheet_stylesheet(is_dark))
        appearance.surface(self, is_dark)
        self.card.set_dark(is_dark)
        self.account.set_dark(is_dark)
        self.status.set_dark(is_dark)
        self.handoff.set_dark(is_dark)
        self.privacy.set_dark(is_dark)


__all__ = ["SubmitSheet", "publication_logo", "recent_first", "rules_words"]
