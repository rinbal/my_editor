# SPDX-FileCopyrightText: 2026 rinbal
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Pins the Publish menu and the account chip as the Human Interface
Guidelines ask for them.

What must hold:

  A command that acts for an account is dimmed while no account is in use,
  instead of answering a click with an alert. Publishing and importing are
  not: they ask for the name on the way (_with_account), and go on. The one
  way to an account and the membership stay available too. Back Up Account
  and Move Key to an App also need the key kept on this computer.

  The menu is named for what one does there: putting a text out, looking
  at what one has, bringing something in, and last one entry for the
  account; titles say what the command does in plain words.

  The account chip is announced as the account, and named by the person's
  name, never by a key in hex.

  Once no account is in use, the Drafts panel goes with the account chip.
"""

import os
import sys
import types
from types import SimpleNamespace

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QObject, Signal  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from test_commands import StandIn  # noqa: E402

PK = "ab" * 32


@pytest.fixture(scope="module", autouse=True)
def qt_app():
    app = QApplication.instance() or QApplication(sys.argv)
    yield app


def window_with(account, *, article=True):
    """The window's commands and menus, for ``account`` (None: no account),
    with an ``article`` in front (a text written here, which is one or
    can become one) or another document."""
    from main_window import MainWindow
    win = StandIn()
    MainWindow._build_actions(win)
    MainWindow._build_menu(win)
    for name in ("_LOCAL_KEY_COMMANDS", "_DOCUMENT_COMMANDS", "_DOCUMENT_PREFIXES",
                 "_BEGIN_AN_ACCOUNT"):
        setattr(win, name, getattr(MainWindow, name))
    win._is_document_command = types.MethodType(MainWindow._is_document_command, win)
    win._document_commands_dimmed = False      # the Import tab is not in front
    win._dimmed_were_enabled = {}
    win._place_account_entry = types.MethodType(MainWindow._place_account_entry, win)
    win.nostr_state = SimpleNamespace(active=account is not None)
    win._profile_store = SimpleNamespace(default=lambda: account)
    win.current_editor = lambda: None
    win._can_be_an_article = lambda _ed: article
    MainWindow._update_nostr_commands(win)
    return win


def enabled(win, command_id):
    return win.commands.action(command_id).isEnabled()


# Offered without an account: the one way to it, the membership, and what
# asks for the name on the way.
WAYS_IN = ("nostr.create_account", "nostr.membership", "nostr.publish_article",
           "nostr.publish_note", "nostr.imports")


def test_without_an_account_its_commands_are_dimmed_and_the_ways_in_are_not():
    win = window_with(None)
    for command in win.commands.commands():
        if command.nostr and command.id not in WAYS_IN:
            assert not enabled(win, command.id), command.id
    for command_id in WAYS_IN:
        assert enabled(win, command_id), command_id


def test_an_account_in_a_signer_app_has_everything_but_the_key_commands():
    win = window_with(SimpleNamespace(is_local=False, user_pubkey=PK))
    for command in win.commands.commands():
        if command.nostr:
            expected = command.id not in ("nostr.backup_account", "nostr.move_to_signer")
            assert enabled(win, command.id) == expected, command.id


def test_an_account_kept_here_has_every_command():
    win = window_with(SimpleNamespace(is_local=True, user_pubkey=PK))
    assert all(enabled(win, c.id) for c in win.commands.commands() if c.nostr)


def test_without_a_servers_address_handing_in_is_not_in_the_menu():
    # ME-10: the build ships without an address. The command was offered
    # all the same and ended in a sheet that could do nothing, while the
    # Einreichungen view is left out in that state. The commands follow
    # the view: not offered (hidden, not dimmed).
    from main_window import MainWindow
    win = window_with(SimpleNamespace(is_local=False, user_pubkey=PK))
    ours = [win.commands.action(name) for name in ("nostr.submit_publication",
                                                   "nostr.submissions")]
    MainWindow._offer_submitting(win, False)
    assert not any(action.isVisible() or action.isEnabled() for action in ours)
    MainWindow._offer_submitting(win, True)
    assert all(action.isVisible() and action.isEnabled() for action in ours)


def test_submitting_to_a_publication_is_for_a_text_written_here():
    # Plan 10.2: with the two ways to publish, and for an article; never
    # without an account. UX-M1: also for a written text that is not an
    # article yet (it becomes one as the command is chosen), so it is not
    # found dimmed with nothing saying why; another document never.
    account = SimpleNamespace(is_local=False, user_pubkey=PK)
    entries = nostr_menu(window_with(account))
    at = entries.index("nostr.publish_article")
    assert entries[at + 1:at + 3] == ["nostr.publish_note", "nostr.submit_publication"]
    assert enabled(window_with(account), "nostr.submit_publication")
    assert not enabled(window_with(account, article=False), "nostr.submit_publication")
    assert not enabled(window_with(None), "nostr.submit_publication")
    title = {c.id: c.title for c in window_with(None).commands.commands()}
    assert title["nostr.submit_publication"] == "Send to an Editorial Team…"


def test_a_command_dimmed_for_the_import_tab_gets_the_account_state_later():
    from main_window import MainWindow
    win = window_with(None)
    win._document_commands_dimmed = True
    win.nostr_state.active = True
    win._profile_store = SimpleNamespace(default=lambda: SimpleNamespace(is_local=False))
    MainWindow._update_nostr_commands(win)
    # Inserting is a document command: it stays dimmed while the tab is in
    # front, and is remembered as enabled for when it goes.
    assert not enabled(win, "nostr.insert_image")
    assert win._dimmed_were_enabled["nostr.insert_image"] is True
    assert enabled(win, "nostr.media_library")


def nostr_menu(win):
    return names(win.m_publish)


def names(menu):
    return ["-" if action.isSeparator() else action.objectName()
            for action in menu.actions() if action.menu() is None or action.isVisible()]


def test_the_menu_ends_with_one_entry_for_the_account():
    # Without one: the one way to it. With one: what belongs to it, in a
    # menu of its own, another account and leaving it last.
    win = window_with(None)
    entries = nostr_menu(win)
    assert win.m_publish.title() == "&Publish"
    assert entries[-2:] == ["nostr.membership", "nostr.create_account"]
    assert win.commands.action("nostr.create_account").text() == "Set Up Account…"
    win = window_with(SimpleNamespace(is_local=True, user_pubkey=PK))
    assert "nostr.create_account" not in nostr_menu(win)
    assert names(win.m_account) == ["nostr.edit_profile", "nostr.backup_account",
                                    "nostr.move_to_signer", "nostr.draft_relays", "-",
                                    "nostr.create_account", "nostr.sign_out"]
    assert win.commands.action("nostr.create_account").text() == "Add Account…"


def test_titles_say_what_the_command_does():
    win = window_with(None)
    title = {c.id: c.title for c in win.commands.commands()}
    assert title["nostr.create_account"] == "Set Up Account…"
    assert title["nostr.sign_out"] == "Sign Out"
    assert title["help.about"] == "About MyEditor"


def test_a_command_with_a_checkmark_has_no_ellipsis():
    # An ellipsis promises a window that asks for more; a checkmark says a
    # state is on. One command cannot do both.
    for command in window_with(None).commands.commands():
        if command.checkable:
            assert not command.title.endswith(("…", "...")), command.title


def test_the_chip_is_the_account_and_named_by_the_person():
    from nostr.ui.profile_chip import ProfileChip
    chip = ProfileChip()
    assert chip.accessibleName() == "Account"
    chip.set_profile("Alice", PK)
    assert chip.toolTip() == "Alice"
    chip.set_profile("", PK)
    assert chip.toolTip().startswith("npub1") and PK[:8] not in chip.toolTip()


def test_an_account_without_a_name_is_shown_by_its_public_key():
    from nostr.profiles import Profile
    profile = Profile(user_pubkey=PK, bunker_pubkey="", bunker_relays=[],
                      local_secret_hex="")
    assert profile.npub_short().startswith("npub1")
    assert "…" in profile.npub_short()


def test_the_drafts_panel_goes_when_no_account_is_in_use():
    from main_window import MainWindow
    hidden, toggles = [], []
    win = SimpleNamespace(_hide_drafts_panel=lambda: hidden.append(True),
                          _show_pane_toggles=toggles.append,
                          _update_article_headers=lambda: None,
                          _redraw_badges=lambda: None,
                          _cancel_upload_waits=lambda: None)
    MainWindow._on_nostr_in_use_changed(win, True)
    assert hidden == [] and toggles == [True]
    # The panel and its toolbar toggles go together.
    MainWindow._on_nostr_in_use_changed(win, False)
    assert hidden == [True] and toggles == [True, False]


def test_publishing_is_said_in_words_without_an_event_id():
    """The status bar said "Published to Nostr: 3/5 relays · note1qy2…";
    it now says the note or article is published, and never how many
    relays took it (lessons 36)."""
    from main_window import MainWindow
    said = []
    win = SimpleNamespace(status=SimpleNamespace(showMessage=lambda text, ms=0, **context: said.append(text)))
    win._say_published = lambda results, article: MainWindow._say_published(
        win, results, article=article)
    every = [("wss://a", True, ""), ("wss://b", True, "")]
    some = [("wss://a", True, ""), ("wss://b", False, "blocked")]
    MainWindow._on_nostr_note_published(win, "ab" * 32, every)
    MainWindow._on_nostr_article_published(win, "naddr1xyz", some)
    assert said == ["Your short post is public now.", "Your text is public now."]
    assert not any("note1" in text or "naddr" in text for text in said)


# -- one way to an account (_with_account) --------------------------------------------

class AccountWindow(QObject):
    finished = Signal(int)
    have_account = Signal()


def window_asking(store):
    """MainWindow's way to an account, with windows that only signal."""
    from main_window import MainWindow
    opened = []

    class Host(QObject):
        _with_account = MainWindow._with_account
        _ask_for_account = MainWindow._ask_for_account
        _account_window_next = MainWindow._account_window_next
        _account_window_opened = MainWindow._account_window_opened
        _account_window_closed = MainWindow._account_window_closed

        def _on_nostr_connect(self):
            self._account_window_opened(opened.append("sign in") or sign_in)

    sign_in, asked = AccountWindow(), AccountWindow()
    host = Host()
    host._after_account = host._next_account_window = None
    host._profile_store = SimpleNamespace(default=lambda: store.get("account"))
    host._accounts = SimpleNamespace(
        create_account=lambda purpose="": opened.append(purpose or "name") or asked)
    return host, asked, sign_in, opened


def test_what_an_account_was_wanted_for_goes_on_once_there_is_one():
    store, done = {}, []
    host, asked, _sign_in, opened = window_asking(store)
    host._with_account(lambda: done.append("published"), purpose="publish")
    assert opened == ["publish"] and done == []
    store["account"] = object()
    asked.finished.emit(1)
    QApplication.processEvents()
    assert done == ["published"]
    host._with_account(lambda: done.append("again"))          # one is in use: at once
    assert done == ["published", "again"] and opened == ["publish"]


def test_leaving_the_question_leaves_it_at_that():
    store, done = {}, []
    host, asked, _sign_in, _opened = window_asking(store)
    host._with_account(lambda: done.append("published"))
    asked.finished.emit(0)
    QApplication.processEvents()
    store["account"] = object()                                # made later, elsewhere
    host._account_window_closed()
    assert done == []


def test_signing_in_instead_goes_on_with_the_same_thing():
    store, done = {}, []
    host, asked, sign_in, opened = window_asking(store)
    host._with_account(lambda: done.append("published"))
    asked.have_account.emit()                                  # said first, then it closes
    asked.finished.emit(0)
    QApplication.processEvents()
    assert opened == ["name", "sign in"] and done == []
    store["account"] = object()
    sign_in.finished.emit(1)
    QApplication.processEvents()
    assert done == ["published"]
