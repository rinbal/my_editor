# SPDX-FileCopyrightText: 2026 rinbal
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Keeps the lock and the globe at the tabs true (reach_pill.py) for the
text in front, by the one rule of nostr/reach.py.

What was published of a text is known from its details (the record a
publication leaves in the document and its draft), from the account's own
Published list, which also knows a version published on another device,
or from this computer's memory of link names. A short post has no
details: the tab it went out from remembers it while it is open.

A text handed in to an editorial team has the submission's pill instead
(submission_pill.py): that says who reads it.
"""

from __future__ import annotations

import os
from dataclasses import replace
from typing import List, Optional

import shiboken6
from PySide6.QtCore import QObject, QTimer

from i18n import _

from ..article_details import ArticleDetails, default_title
from ..publisher import is_publishable_cover
from ..published import PublishedItem
from ..reach import Published, Reach, fingerprint
from .reach_pill import Line, PublishButton, ReachPill, ReachPopover, is_today, when_text

TYPING_MS = 500
# Below these widths of the window the button goes, then the pill's word.
BUTTON_ROOM, WORD_ROOM = 720, 560


class ReachHost(QObject):
    """``window`` is the main window: the tabs and what they hold."""

    def __init__(self, window, pill: ReachPill, button: PublishButton) -> None:
        super().__init__(window)
        self._window, self.pill, self.button = window, pill, button
        self.popover: Optional[ReachPopover] = None
        self._typing = QTimer(self)
        self._typing.setSingleShot(True)
        self._typing.setInterval(TYPING_MS)
        self._typing.timeout.connect(self.refresh)
        pill.clicked.connect(lambda: self.open())
        button.clicked.connect(self._on_button)

    # -- the rule, for a tab ---------------------------------------------------------

    def published_of(self, ed) -> Optional[Published]:
        """The version of ``ed``'s text that readers see, None for a text
        that never went out."""
        window = self._window
        short = getattr(ed, "_short_post", None)
        details = window._article_details_of(ed)
        record = details.publication
        profile = window._profile_store.default()
        author = profile.user_pubkey.lower() if profile is not None else ""
        listed = self._listed(author, details.identifier) if details.identifier else None
        if listed is not None and (record is None or listed.created_at > record.version_at):
            record = ArticleDetails.from_published_event(
                listed.event, first_published=listed.first_published).publication
        if record is not None:
            known = Published(record.author, record.event_id, record.identifier,
                              record.published_at, record.version_at or record.published_at,
                              record.digest)
        else:
            first = (window._first_publications.get(author, details.identifier)
                     if details.identifier and author else None)
            known = (Published(author, "", details.identifier, int(first), int(first))
                     if first else None)
        return known if known is not None and not self._is_gone(known) else short

    def _is_gone(self, known: Published) -> bool:
        return self._window._published.is_gone(PublishedItem({
            "id": known.event_id, "pubkey": known.author, "kind": 30023, "content": "",
            "created_at": known.version_at, "tags": [["d", known.identifier]]}))

    def _listed(self, author: str, identifier: str) -> Optional[PublishedItem]:
        return next((item for item in self._window._published.items()
                     if item.is_article and item.identifier == identifier
                     and item.pubkey == author), None)

    def fingerprint_of(self, ed) -> str:
        """What readers would see of the text if it went out now."""
        window = self._window
        content = window._publish_text(ed, "markdown").rstrip()
        details = window._article_details_of(ed)
        return fingerprint(
            content, title=details.title or default_title(content, window._preview_name),
            summary=details.summary,
            image=details.image if is_publishable_cover(details.image) else "",
            hashtags=details.hashtags)

    def reach_of(self, ed) -> Reach:
        published = self.published_of(ed)
        if published is None:
            return Reach.PRIVATE
        now = self.fingerprint_of(ed)
        same = getattr(ed, "_reads_as_published", None)
        if same is None or same[0] != published.event_id:
            # Not compared before: by the record's fingerprint, or, where
            # there is none, taken as what readers see until it is changed.
            same = ed._reads_as_published = (published.event_id, published.digest or now)
        return Reach.PUBLIC if now in (same[1], published.digest) else Reach.CHANGED

    def reads_as_published(self, ed) -> None:
        """``ed`` shows what readers see, however its Markdown is written:
        just published from it, or just opened from the Published list."""
        published = self.published_of(ed)
        if published is not None:
            ed._reads_as_published = (published.event_id, self.fingerprint_of(ed))

    def _keep_as_published(self, ed) -> None:
        """The record says what the text read like here as it went out, so
        its next draft is not taken for changed where publishing wrote
        something of it another way (a mention, a picture's address)."""
        details = self._window._article_details_of(ed)
        if details.publication is not None:
            self._window._set_article_details(ed, details.with_changes(publication=replace(
                details.publication, digest=self.fingerprint_of(ed))))

    # -- showing it -------------------------------------------------------------------

    def refresh(self, *, typing: bool = False) -> None:
        """At once, or once the typing pauses."""
        if typing:
            self._typing.start()
            return
        self._typing.stop()
        window = self._window
        ed = window.current_editor()
        shown = (ed is not None and window.nostr_state.active and window._is_a_text(ed)
                 and not window.submission_pill.sid)
        reach = self.reach_of(ed) if shown else None
        # The empty lists offer to do something with this text, if there is one.
        text = ed is not None and window._is_a_text(ed)
        for view in (window._drafts_panel, window._published_view, window._submissions_view):
            view.set_text_in_front(text)
        self.pill.show_reach(reach)
        self.button.show_reach(reach)
        self.fit()

    def fit(self) -> None:
        """What the tab row has room for: never at the cost of the tabs."""
        width = self._window.width()
        self.pill.set_compact(width < WORD_ROOM)
        if self.pill.reach is not None:
            self.button.setVisible(width >= BUTTON_ROOM)

    def apply_theme(self, is_dark: bool) -> None:
        self.pill.apply_theme(is_dark)
        self.button.apply_theme(is_dark)

    def _name(self, author: str) -> str:
        profile = next((p for p in self._window._profile_store.list()
                        if p.user_pubkey.lower() == author), None)
        return profile.display_name if profile is not None else ""

    def lines(self, ed) -> List[Line]:
        reach, published = self.reach_of(ed), self.published_of(ed)
        place = self._place(ed, reach)
        if published is None:
            return [Line("lock", _("Only you"), _("Private until you publish it")), place]
        name = self._name(published.author)
        under = _("under the name {name}").format(name=name) if name else ""
        link = dict(action=_("Copy Link"), key="copy")
        if reach is Reach.PUBLIC:
            since = _("Since {when}").format(when=when_text(published.since))
            lines = [Line("globe", _("Everyone can read it"),
                          ", ".join(part for part in (since, under) if part), **link)]
        else:
            version = when_text(published.version_at)
            lines = [Line("globe", _("Everyone reads the version of {time}").format(time=version)
                          if is_today(published.version_at) else
                          _("Everyone reads the version of {date}").format(date=version),
                          under[:1].upper() + under[1:], **link),
                     Line("lock", _("Only you see your changes"),
                          _("Until you publish them") if published.identifier else
                          _("Publishing them makes a second post"))]
        return lines + ([place] if place is not None else [])

    def _place(self, ed, reach: Reach) -> Optional[Line]:
        """Where the text is kept."""
        unsaved = ed.document().isModified()
        binding = getattr(ed, "_draft_binding", None)
        path = getattr(ed, "_file_path", None)
        save = dict(action=_("Save"), key="save")
        changed = _("Your last changes are not saved yet")
        if binding is not None:
            return Line("devices", _("On all your devices"),
                        changed if unsaved else _("Saved: {when}").format(
                            when=when_text(binding.created_at)), **(save if unsaved else {}))
        if path:
            return Line("computer", _("On this computer"),
                        changed if unsaved else os.path.basename(path),
                        **(save if unsaved else {}))
        if reach is Reach.PUBLIC:
            return None                     # readers have it, and so does its writer
        return Line("computer", _("Not saved yet"), _("Save it to keep it"),
                    action=_("Save…"), key="save")

    def open(self, title: str = "") -> None:
        """Who can read it; with a ``title``, only what is said right after
        publishing: that everyone can, and the link."""
        ed = self._window.current_editor()
        if ed is None or not self.pill.isVisible():
            return
        popover = self.popover = ReachPopover(
            title or _("Who can read this?"),
            self.lines(ed)[:1] if title else self.lines(ed),
            is_dark=self._window.is_dark_theme, parent=self._window)
        popover.chosen.connect(self._on_chosen)
        popover.show_under(self.pill)

    # -- what is done with it ------------------------------------------------------------

    def item_of(self, ed) -> Optional[PublishedItem]:
        """What went out, as the Published list has it."""
        published = self.published_of(ed)
        if published is None:
            return None
        listed = (self._listed(published.author, published.identifier) if published.identifier
                  else self._window._published.item(published.event_id))
        if listed is not None:
            return listed
        return PublishedItem({
            "id": published.event_id, "pubkey": published.author,
            "kind": 30023 if published.identifier else 1,
            "created_at": published.version_at, "content": "",
            "tags": [["d", published.identifier]] if published.identifier else []})

    def _on_button(self) -> None:
        if self.button.views:
            item = self.item_of(self._window.current_editor())
            if item is not None:
                self._window._published_view.read(item)
        else:
            self._window._on_nostr_publish_text()

    def _on_chosen(self, key: str) -> None:
        if key == "save":
            self._window.act_save.trigger()
            return
        item = self.item_of(self._window.current_editor())
        if key == "copy" and item is not None:
            self._window._published_view.copy_link(item)

    def went_out(self, ed, short_post: Optional[Published] = None) -> bool:
        """``ed``'s text was published just now. Says so at the tab, with
        its link at hand; False when the tab is not in front or the window
        has no room for the pill."""
        if not shiboken6.isValid(ed) or self._window._editor_widget_index(ed) < 0:
            return False
        ed._short_post = short_post
        self.reads_as_published(ed)
        self._keep_as_published(ed)
        self.refresh()
        if ed is not self._window.current_editor() or not self.pill.isVisible():
            return False
        QTimer.singleShot(0, self, lambda: self.open(_("Your text is public now")))
        return True

    def taken_back(self, item: PublishedItem) -> None:
        """``item`` was deleted: an open text of it is private again."""
        window = self._window
        if item.is_article:
            window._first_publications.forget(item.pubkey, item.identifier)
        for ed in window._all_editors():
            published = self.published_of(ed)
            if published is None or published.author != item.pubkey:
                continue
            if item.is_article and published.identifier == item.identifier:
                window._set_article_details(
                    ed, window._article_details_of(ed).with_changes(publication=None))
            elif published.event_id == item.id:
                ed._short_post = None
        self.refresh()
