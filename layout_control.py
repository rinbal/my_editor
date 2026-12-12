# SPDX-FileCopyrightText: 2026 rinbal
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The window's layout control: which columns stand beside the document.

    ╭──────────────╮
    │ [▮▮▯] ▮▯  ▯  │   folders, files and document · files and document ·
    ╰──────────────╯   the document alone

One control at the far leading edge of the window's top band, where
Apple's guidelines put the button that shows and hides a sidebar
(Toolbars: "Elements that let people ... show or hide a sidebar appear
at the far leading edge"), and where Windows and GNOME keep theirs: on
the pane it controls, never among the document tabs. Each segment is a
small picture of the window it gives, so the control says what a click
does and which layout is in use now.

The three layouts are steps, as in Ulysses and Bear (library, sheet list
and editor · sheet list and editor · editor only): the folders never
stand without the list that shows what is in them.
"""

from __future__ import annotations

from typing import Optional

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QWidget

from i18n import _
from segmented_control import SegmentedControl

# The layouts, from the most beside the document to nothing.
FOLDERS_LAYOUT, FILES_LAYOUT, DOCUMENT_LAYOUT = "folders", "files", "document"
LAYOUTS = (FOLDERS_LAYOUT, FILES_LAYOUT, DOCUMENT_LAYOUT)


class LayoutControl(SegmentedControl):
    """Three segments, one per layout; ``chosen(layout)`` when one is
    picked, ``set_current(layout)`` to show the layout in use."""

    def __init__(self, *, dark: bool = False, parent: Optional[QWidget] = None) -> None:
        super().__init__(dark=dark, parent=parent)
        self.setObjectName("layout_control")
        self.setAccessibleName(_("Layout"))
        self.set_segments([
            (FOLDERS_LAYOUT, _("Folders, Files and Document"), ""),
            (FILES_LAYOUT, _("Files and Document"), ""),
            (DOCUMENT_LAYOUT, _("Document Only"), ""),
        ])
        for segment, glyph in zip(self.segments,
                                  ("layout_folders", "layout_files", "layout_text")):
            segment.set_glyph(glyph)

    def focus_current(self) -> None:
        """The keys on the segment of the layout in use."""
        for segment in self.segments:
            if segment.key == self.current():
                segment.setFocus(Qt.FocusReason.TabFocusReason)
