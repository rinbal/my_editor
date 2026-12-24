# SPDX-FileCopyrightText: 2026 rinbal
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Keeps the lock and the globe at the tabs true (reach_pill.py) for the
text in front, by the one rule of nostr/reach.py.

What was published of a text is known from its details (the record a
publication leaves in the document and its draft), from the account's own
Published list, which also knows a version published on another device,
from this computer's memory of what went out, or from the tab, which goes
on knowing it while another account is in use. A short post has no
details: the tab it went out from remembers it, and this computer what it
read like.

An article none of them knows is called private once the Published list
was read, which is asked for as soon as such a text is in front. Until
then it is a draft of which that is not known, never "Private".

A text handed in to an editorial team has the submission's pill instead
(submission_pill.py): that says who reads it.
"""

from __future__ import annotations

import os
from dataclasses import replace
from typing import List, NamedTuple, Optional, Tuple

import shiboken6
from PySide6.QtCore import QObject, Qt, QTimer

from i18n import _

from ..article_details import ArticleDetails, default_title
from ..drafts import INNER_KIND_LONG_FORM
from ..first_publications import Version
from ..published import LOADING, READY, PublishedItem
from ..reach import Published, Reach, fingerprint
from .reach_pill import Line, PublishButton, ReachPill, ReachPopover, is_today, when_text

TYPING_MS = 500
# What the documents keep of their row: two of them with their names.
TABS_ROOM = 240


class Reading(NamedTuple):
    """Who can read a text, and the version readers see (None: none)."""

    reach: Reach
    published: Optional[Published] = None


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

    def read(self, ed) -> Reading:
        content = self._content(ed)
        article = self._article_out(ed)
        found = []
        if article is not None:
            same = self._reads_as(ed, article, content)
            found.append((Reach.PUBLIC if same else Reach.CHANGED, article))
        post = self._short_post_of(ed, fingerprint(content))
        if post is not None:
            found.append((Reach.PUBLIC if post.digest == fingerprint(content)
                          else Reach.CHANGED, post))
        if not found:
            return Reading(Reach.UNKNOWN if self._may_be_out(ed) else Reach.PRIVATE)
        # What reads as the text does now, the newest of it; else the article.
        as_it_is = [each for each in found if each[0] is Reach.PUBLIC]
        return Reading(*max(as_it_is, key=lambda each: each[1].version_at, default=found[0]))

    def reach_of(self, ed) -> Reach:
        return self.read(ed).reach

    def published_of(self, ed) -> Optional[Published]:
        """The version of ``ed``'s text that readers see, None for a text
        that never went out."""
        return self.read(ed).published

    def _account(self) -> str:
        profile = self._window._profile_store.default()
        return profile.user_pubkey.lower() if profile is not None else ""

    def _article_named(self, ed) -> Tuple[str, str]:
        """Whose article ``ed`` is and its link name ("" for a text that has
        none): its details', its draft's, that of the published article it
        edits, whichever account is in use; a file has the one it would be
        published under, when an article is out there under it."""
        window, account = self._window, self._account()
        details = window._article_details_of(ed)
        binding = getattr(ed, "_draft_binding", None)
        if binding is not None and binding.inner_kind == INNER_KIND_LONG_FORM:
            return binding.profile_pubkey.lower() or account, details.identifier or binding.identifier
        article = getattr(ed, "_published_article", None)
        if binding is None and article is not None:
            return ed._published_author, details.identifier or article.identifier
        author = details.publication.author if details.publication is not None else account
        name = details.identifier
        if not name and getattr(ed, "_file_path", None):
            made = window._link_name_for_file(ed._file_path, author)
            if window._first_publications.get(author, made) or self._listed(author, made):
                name = made
        return author, name

    def _article_out(self, ed) -> Optional[Published]:
        """The article of ``ed`` as readers see it, None when none is known."""
        window = self._window
        author, name = self._article_named(ed)
        record = window._article_details_of(ed).publication
        known = [] if record is None else [Published(
            record.author, record.event_id, record.identifier, record.published_at,
            record.version_at or record.published_at, record.digest)]
        listed = self._listed(author, name) if name else None
        if listed is not None:
            seen = ArticleDetails.from_published_event(
                listed.event, first_published=listed.first_published).publication
            known.append(Published(author, seen.event_id, name, seen.published_at,
                                   seen.version_at, seen.digest))
        here = getattr(ed, "_article_out", None)
        if here is not None and (here.author, here.identifier) == (author, name):
            known.append(here)
        first = window._first_publications.get(author, name) if name and not known else None
        if first:
            known.append(Published(author, "", name, int(first), int(first)))
        newest = max(known, key=lambda version: version.version_at, default=None)
        if newest is not None and self._is_gone(newest):
            newest = None
        ed._article_out = newest
        return newest

    def _short_post_of(self, ed, digest: str) -> Optional[Published]:
        post = getattr(ed, "_short_post", None)
        if post is not None and post.digest == digest:
            return post
        account, memory = self._account(), self._window._first_publications
        event_id = memory.short_post(account, digest) if account else ""
        if not event_id:
            return post
        at = memory.version(event_id).at
        return Published(account, event_id, "", at, at, digest)

    def _is_gone(self, known: Published) -> bool:
        return self._window._published.is_gone(PublishedItem({
            "id": known.event_id, "pubkey": known.author, "kind": 30023, "content": "",
            "created_at": known.version_at, "tags": [["d", known.identifier]]}))

    def _listed(self, author: str, identifier: str) -> Optional[PublishedItem]:
        return next((item for item in self._window._published.items()
                     if item.is_article and item.identifier == identifier
                     and item.pubkey == author), None)

    def _may_be_out(self, ed) -> bool:
        """Whether an article nothing is known of may be public all the
        same: published on another computer, and the account's Published
        list is not read, or it is another account's article."""
        author, name = self._article_named(ed)
        return bool(name) and not (author == self._account()
                                   and self._window._published.state == READY)

    def wants_published_list(self) -> bool:
        """Whether the text in front has a name an article may be public
        under, so the list is worth reading (_follow_account_in_published)."""
        ed = self._window.current_editor()
        return self._shows(ed) and bool(getattr(ed, "_file_path", None)
                                        or self._article_named(ed)[1])

    # -- what a text reads like --------------------------------------------------------

    def _content(self, ed) -> str:
        return self._window._publish_payload(ed, "markdown", keep_local=True)[0].rstrip()

    def text_of(self, ed) -> str:
        """The fingerprint of the text alone, as a short post goes out."""
        return fingerprint(self._content(ed))

    def fingerprint_of(self, ed, content: Optional[str] = None) -> str:
        """What readers would see of the article if it went out now."""
        window = self._window
        content = self._content(ed) if content is None else content
        details = window._article_details_of(ed)
        return details.with_changes(
            title=details.title or default_title(content, window._preview_name),
            image=window._cover_sent(ed, details.image)).fingerprint(content)

    def _reads_as(self, ed, article: Published, content: str) -> bool:
        """Whether publishing ``ed`` would change nothing for readers."""
        if self._article_named(ed)[1] != article.identifier:
            return False                        # another address: another article
        if article.author != self._account():
            # Its details are not at hand under another account, its words are.
            words = fingerprint(content)
            if getattr(ed, "_words_published", (None,))[0] != article.event_id:
                ed._words_published = (article.event_id, words)
            return ed._words_published[1] == words
        now = self.fingerprint_of(ed, content)
        same = getattr(ed, "_reads_as_published", None)
        if same is None or same[0] != article.event_id:
            # Not compared before: by what is remembered of it, or, where
            # nothing is, taken as what readers see until it is changed.
            here = self._window._first_publications.version(article.event_id)
            same = ed._reads_as_published = (
                article.event_id, here.digest if here is not None else article.digest or now)
        as_out = now in (same[1], article.digest)
        if as_out:
            ed._words_published = (article.event_id, fingerprint(content))
        return as_out

    def reads_as_published(self, ed) -> None:
        """``ed`` shows the article as readers see it, however its Markdown
        is written: just published from it, or just opened from the
        Published list. Its record says so, and its next draft is not taken
        for changed where publishing wrote something of it another way (a
        mention, a picture's address)."""
        article = self._article_out(ed)
        if article is None:
            return
        digest = self.fingerprint_of(ed)
        ed._reads_as_published = (article.event_id, digest)
        self._remember(article, digest)
        own = getattr(ed, "_published_article", None)
        details = self._window._article_details_of(ed)
        if own is not None and own is details:
            ed._published_article = replace(own, publication=replace(own.publication,
                                                                     digest=digest))
        elif details.publication is not None:
            self._window._set_article_details(ed, details.with_changes(
                publication=replace(details.publication, digest=digest)))

    def _remember(self, out: Published, digest: str) -> None:
        if out.event_id:
            self._window._first_publications.went_out(out.event_id, Version(
                out.author, out.identifier, out.version_at, digest))

    def restore(self, ed, short_post: object) -> None:
        """``ed`` came back after a restart: the short post it went out as
        (recovery.tab_identity), by what this computer remembers of it."""
        version = (self._window._first_publications.version(short_post)
                   if isinstance(short_post, str) else None)
        if version is not None and not version.identifier:
            ed._short_post = Published(version.author, short_post, "", version.at, version.at,
                                       version.digest)

    # -- showing it -------------------------------------------------------------------

    def refresh(self, *, typing: bool = False) -> None:
        """At once, or once the typing pauses."""
        if typing:
            self._typing.start()
            return
        self._typing.stop()
        window = self._window
        ed = window.current_editor()
        reach = self.reach_of(ed) if self._shows(ed) else None
        # The answer is on its way: nothing is said until it is here.
        asking = reach is Reach.UNKNOWN and window._published.state == LOADING
        # The empty lists offer to do something with this text, if there is one.
        text = ed is not None and window._is_a_text(ed)
        for view in (window._drafts_panel, window._published_view, window._submissions_view):
            view.set_text_in_front(text)
        self.pill.show_reach(None if asking else reach,
                             team=reach is not None and window._handed_in_to_standup(ed))
        self.button.show_reach(reach)
        window._article_headers.show_public(ed, reach is Reach.PUBLIC)
        self.fit()
        if window._published.account is None and self.wants_published_list():
            window._follow_account_in_published()

    def _shows(self, ed) -> bool:
        window = self._window
        return (ed is not None and window.nostr_state.active and window._is_a_text(ed)
                and not window.submission_pill.sid)

    def fit(self) -> None:
        """What the row of documents has room for, never at their cost: the
        button goes first (Publish is in its menu), then the pill's word."""
        corner = self.pill.parentWidget()
        if corner is None or self.button.reach is None:
            return
        row = corner.layout()
        others = [row.itemAt(i).widget() for i in range(row.count())]
        others = sum(widget.sizeHint().width() + row.spacing() for widget in others
                     if widget not in (None, self.pill, self.button) and not widget.isHidden())
        tabs = self._window.tabs
        left = tabs.cornerWidget(Qt.Corner.TopLeftCorner)
        if left is not None and not left.isHidden():
            others += left.sizeHint().width()
        room = tabs.width() - others - TABS_ROOM
        self.pill.set_compact(False)
        word = 0 if self.pill.isHidden() else self.pill.sizeHint().width() + row.spacing()
        self.pill.set_compact(room < word)
        self.button.setVisible(room >= word + self.button.sizeHint().width() + row.spacing())

    def apply_theme(self, is_dark: bool) -> None:
        self.pill.apply_theme(is_dark)
        self.button.apply_theme(is_dark)

    def _name(self, author: str) -> str:
        profile = next((p for p in self._window._profile_store.list()
                        if p.user_pubkey.lower() == author), None)
        return profile.display_name if profile is not None else ""

    def lines(self, ed) -> List[Line]:
        reach, published = self.read(ed)
        place = self._place(ed, reach)
        if reach is Reach.UNKNOWN:
            return [Line("lock", _("Your draft"),
                         _("Whether it is public already can’t be checked right now")), place]
        if published is None:
            # What an editorial team was sent stays with it, whatever it said.
            return [Line("lock", _("Only you and the editorial team"),
                         _("It keeps what you sent it"))
                    if self._window._handed_in_to_standup(ed) else
                    Line("lock", _("Only you"), _("Private until you publish it")), place]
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
                          _("Publishing them makes a second post") if not published.identifier
                          else _("Until you publish them")
                          if published.identifier == self._article_named(ed)[1] else
                          _("At this web address they become a second article"))]
        return lines + ([place] if place is not None else [])

    def _place(self, ed, reach: Reach) -> Optional[Line]:
        """Where the text is kept."""
        unsaved = ed.document().isModified()
        binding = getattr(ed, "_draft_binding", None)
        path = getattr(ed, "_file_path", None)
        save = dict(action=_("Save"), key="save")
        changed = _("Your last changes are not saved yet")
        # A file is what Save saves, also where the text has a draft too.
        if path:
            return Line("computer", _("On this computer"),
                        changed if unsaved else os.path.basename(path),
                        **(save if unsaved else {}))
        if binding is not None:
            return Line("devices", _("On all your devices"),
                        changed if unsaved else _("Saved: {when}").format(
                            when=when_text(binding.created_at)), **(save if unsaved else {}))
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

    def went_out(self, ed, short_post: Optional[Published] = None, *,
                 changes: bool = False) -> bool:
        """``ed``'s text was published just now, ``changes`` to one readers
        had before. Says so at the tab, with its link at hand; False when
        the tab is not in front or the window has no room for the pill."""
        if not shiboken6.isValid(ed) or self._window._editor_widget_index(ed) < 0:
            return False
        if short_post is not None:
            ed._short_post = short_post
            self._remember(short_post, short_post.digest)
        else:
            self.reads_as_published(ed)
        self.refresh()
        if ed is not self._window.current_editor() or not self.pill.isVisible():
            return False
        QTimer.singleShot(0, self, lambda: self.open(
            _("Your changes are public now") if changes else _("Your text is public now")))
        return True

    def taken_back(self, item: PublishedItem) -> None:
        """``item`` was deleted: an open text of it is private again."""
        window = self._window
        if item.is_article:
            window._first_publications.forget(item.pubkey, item.identifier)
        else:
            window._first_publications.forget_post(item.id)
        for ed in window._all_editors():
            post = getattr(ed, "_short_post", None)
            if post is not None and post.event_id == item.id:
                ed._short_post = None
            details = window._article_details_of(ed)
            if not item.is_article or self._article_named(ed)[0] != item.pubkey:
                continue
            here = getattr(ed, "_article_out", None)
            if here is not None and here.identifier == item.identifier:
                ed._article_out = None
            if (details.publication is not None
                    and details.publication.identifier == item.identifier):
                window._set_article_details(ed, details.with_changes(publication=None))
        self.refresh()
