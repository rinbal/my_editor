# SPDX-FileCopyrightText: 2026 rinbal
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Where should the text live? The one question when a text is saved for the
first time, or with Save As, while an account is in use: on this computer,
as a file, or on all of the person's devices, as a draft in the account.

Both are private, and the sheet says so first: saving never publishes.
Without an account Save is the system's own dialog and this sheet never
appears. What the text is kept as (an article or a short post) and its
address are decided without asking (nostr/draft_choice.py).

The file comes first and is chosen for a text the account doesn't have
yet, so Return saves where every editor does.
"""

from __future__ import annotations

from enum import Enum
from typing import Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QButtonGroup,
    QDialog,
    QDialogButtonBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QRadioButton,
    QVBoxLayout,
    QWidget,
)

from alerts import answer_return_as_the_system_does, start_on_default
from i18n import _

from . import appearance


class SaveDestination(Enum):
    """Where the text in the tab goes."""

    LOCAL = "local"
    NOSTR_DRAFT = "nostr_draft"


class _DestinationCard(QFrame):
    """One place, all of it to click. Its radio button takes the focus, so
    the places are reached with Tab and chosen with the arrow keys."""

    clicked = Signal()

    def __init__(self, *, title: str, hint: str, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setObjectName("save_dest_card")
        self.setProperty("selected", "false")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFrameShape(QFrame.Shape.NoFrame)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(4)
        head = QHBoxLayout()
        head.setSpacing(8)
        self.radio = QRadioButton()
        self.radio.setAccessibleName(title)
        self.radio.setAccessibleDescription(hint)
        self.radio.clicked.connect(self.clicked)
        head.addWidget(self.radio, 0, Qt.AlignmentFlag.AlignVCenter)
        self.title_label = QLabel(title)
        self.title_label.setObjectName("save_dest_option")
        head.addWidget(self.title_label, 1, Qt.AlignmentFlag.AlignVCenter)
        layout.addLayout(head)
        self.hint_label = QLabel(hint)
        self.hint_label.setObjectName("save_dest_hint")
        self.hint_label.setWordWrap(True)
        layout.addWidget(self.hint_label)

    def set_selected(self, selected: bool) -> None:
        self.setProperty("selected", "true" if selected else "false")
        self.style().unpolish(self)
        self.style().polish(self)
        self.radio.setChecked(selected)

    def mousePressEvent(self, event) -> None:  # noqa: N802, Qt's name
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()
        super().mousePressEvent(event)


class SaveDestinationDialog(QDialog):
    """Asks where the text should live; ``destination`` after ``exec()``
    returned ``QDialog.Accepted``. ``is_public``: readers have a version
    of the text already."""

    def __init__(self, *, default: SaveDestination = SaveDestination.LOCAL,
                 is_public: bool = False, is_dark: bool = True,
                 parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(_("Save"))
        self.setModal(True)
        self._is_dark = is_dark
        self._is_public = is_public
        self._destination = default
        self._build_ui()
        self.apply_theme(is_dark)
        appearance.bind(self)
        self._select(default)

    @property
    def destination(self) -> SaveDestination:
        return self._destination

    # -- building -------------------------------------------------------------

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 22, 24, 18)
        root.setSpacing(12)
        # As high as its words need, in any language.
        root.setSizeConstraint(QVBoxLayout.SizeConstraint.SetFixedSize)
        root.addStrut(392)
        title = QLabel(_("Where should the text live?"))
        title.setObjectName("save_dest_title")
        root.addWidget(title)
        private = QLabel(_("Only you see what you save. Readers see it once you publish it.")
                         if self._is_public else
                         _("Both are private. Only you can read the text."))
        private.setObjectName("save_dest_hint")
        private.setWordWrap(True)
        root.addWidget(private)

        self._local_card = _DestinationCard(
            title=_("On this computer"), hint=_("As a file, in a folder you choose."))
        self._draft_card = _DestinationCard(
            title=_("On all your devices"), hint=_("As a draft in your account."))
        self._group = QButtonGroup(self)
        self._group.setExclusive(True)
        for card, place in ((self._local_card, SaveDestination.LOCAL),
                            (self._draft_card, SaveDestination.NOSTR_DRAFT)):
            self._group.addButton(card.radio)
            card.clicked.connect(lambda place=place: self._select(place))
            card.radio.toggled.connect(lambda on, place=place: on and self._select(place))
            root.addWidget(card)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel
                                   | QDialogButtonBox.StandardButton.Ok)
        self._save = buttons.button(QDialogButtonBox.StandardButton.Ok)
        self._save.setText(_("Continue"))
        answer_return_as_the_system_does(buttons.buttons())
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        root.addSpacing(4)
        root.addWidget(buttons)
        start_on_default(self._save)

    def apply_theme(self, is_dark: bool) -> None:
        self._is_dark = is_dark
        r = appearance.roles(is_dark)
        self.setStyleSheet(appearance.dialog_stylesheet(is_dark) + f"""
            QLabel#save_dest_title {{ font-size: 16px; font-weight: 600; }}
            QLabel#save_dest_option {{ font-weight: 600; }}
            QLabel#save_dest_hint {{ color: {r.muted}; }}
            QFrame#save_dest_card {{ background: {r.control}; border: 1px solid {r.edge};
                                     border-radius: 8px; }}
            QFrame#save_dest_card[selected="true"] {{ background: {r.soft};
                                                      border-color: {r.focus}; }}
            QRadioButton {{ background: transparent; }}
        """)
        appearance.surface(self, is_dark)

    # -- choosing -------------------------------------------------------------

    def _select(self, destination: SaveDestination) -> None:
        self._destination = destination
        local = destination is SaveDestination.LOCAL
        moved = self.focusWidget() in (self._local_card.radio, self._draft_card.radio)
        self._local_card.set_selected(local)
        self._draft_card.set_selected(not local)
        self._save.setText(_("Continue") if local else _("Save"))
        if moved:
            # The keyboard focus goes with the choice, as in a radio group.
            (self._local_card if local else self._draft_card).radio.setFocus()

    def keyPressEvent(self, event) -> None:  # noqa: N802, Qt's name
        if event.key() in (Qt.Key.Key_Up, Qt.Key.Key_Left):
            self._select(SaveDestination.LOCAL)
        elif event.key() in (Qt.Key.Key_Down, Qt.Key.Key_Right):
            self._select(SaveDestination.NOSTR_DRAFT)
        else:
            super().keyPressEvent(event)
