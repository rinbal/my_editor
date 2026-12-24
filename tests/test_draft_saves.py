# SPDX-FileCopyrightText: 2026 rinbal
# SPDX-License-Identifier: AGPL-3.0-or-later
"""A draft being saved, in the real window: closing its tab and quitting
wait for it, and what is written meanwhile stays the tab's. The key app
answers when the test says so; no relay is asked."""

import json
from pathlib import Path

import pytest
from PySide6.QtCore import QObject, Signal
from PySide6.QtWidgets import QDialog

import alerts
import main_window
from nostr.article_details import ArticleDetails
from nostr.draft_choice import StashKind
from nostr.ui import draft_saves
from nostr.ui.save_destination_dialog import SaveDestination
from tests.media_fakes import fake_alert
from tests.test_draft_pictures import ME, computer, picture, until  # noqa: F401


class Job(QObject):
    """DraftPublishJob, until the test says what the relays did."""

    status_changed = Signal(str)
    signed = Signal(dict)
    stashed = Signal(str, str, int)
    completed = Signal(list)
    failed = Signal(str)

    def __init__(self, *, identifier, inner_event, parent, **_kwargs):
        super().__init__(parent)
        self.identifier, self.inner = identifier, inner_event
        self.words, self.can_retry = "The key app didn’t answer.", True

    def start(self):
        pass

    def cancel(self):
        self.blockSignals(True)

    def lands(self):
        self.stashed.emit(self.identifier, "f" * 64, 200)
        self.completed.emit([("wss://relay.example", True, "")])


@pytest.fixture
def jobs(monkeypatch):
    made = []

    def make(**kwargs):
        made.append(Job(**kwargs))
        return made[-1]
    monkeypatch.setattr(main_window, "DraftPublishJob", make)
    monkeypatch.setattr(main_window, "_ask_save_changes", lambda *_args, **_kw: "save")
    monkeypatch.setattr(draft_saves, "_QUIET_MS", 10)
    return made


def written(window, text="Good morning."):
    """A short post, saved before, with new words in it."""
    ed = window.new_tab()
    ed.setPlainText(text)
    window._draft_store.bind_profile(ME.user_pubkey)
    choice = window._draft_choice(ed, ME)
    assert choice.kind is StashKind.NOTE
    window._on_draft_stashed(ed, choice, "e" * 64, 100,
                             window._build_inner_for_choice(ME, choice, text))
    ed.textCursor().insertText("New words. ")
    return ed


def is_open(window, ed) -> bool:
    return window._editor_widget_index(ed) >= 0


def test_a_tab_closed_with_save_goes_once_its_draft_is_saved(computer, jobs, monkeypatch):
    window = computer("here")
    ed = written(window)
    window._insert_asset(ed, window._asset_manager.adopt_bytes(picture("teal"), alt="Sea"),
                         alt="Sea")
    box, shown = fake_alert(click="Cancel")
    monkeypatch.setattr(alerts, "Alert", box)
    window.close_tab(window._editor_widget_index(ed))
    until(lambda: jobs)
    assert is_open(window, ed), "nothing is saved yet"
    jobs[-1].failed.emit("timeout")
    assert [alert.title for alert in shown] == ["Your draft wasn’t saved"]
    assert is_open(window, ed) and ed.document().isModified()

    window.close_tab(window._editor_widget_index(ed))
    until(lambda: len(jobs) == 2)
    jobs[-1].lands()
    assert not is_open(window, ed)
    assert "New words." in jobs[-1].inner["content"]


def test_a_new_text_closed_with_save_is_asked_where_it_should_live(computer, jobs, monkeypatch):
    window = computer("here")
    asked = []

    class Question:
        destination = SaveDestination.NOSTR_DRAFT

        def __init__(self, **_kwargs):
            asked.append("where")

        def exec(self):
            return QDialog.DialogCode.Accepted

    monkeypatch.setattr(main_window, "SaveDestinationDialog", Question)
    ed = window.new_tab()
    ed.textCursor().insertText("Good morning.")
    window.close_tab(window._editor_widget_index(ed))
    assert asked == ["where"] and is_open(window, ed)
    jobs[-1].lands()
    assert not is_open(window, ed)


def test_what_is_written_while_a_draft_is_saved_goes_with_the_next_save(computer, jobs):
    window = computer("here")
    ed = written(window)
    assert window.save() is False, "on its way is not saved"
    ed.textCursor().insertText("More. ")
    assert window.save() is False and len(jobs) == 1, "one after the other"
    window.close_tab(window._editor_widget_index(ed))
    jobs[0].lands()
    assert is_open(window, ed) and len(jobs) == 2 and "More." in jobs[1].inner["content"]
    jobs[1].lands()
    assert not is_open(window, ed)


def test_a_title_changed_while_the_draft_is_saved_stays_and_is_not_saved_yet(computer, jobs):
    window = computer("here")
    ed = window.new_tab()
    ed.setPlainText("Good morning.")
    window._set_article_details(ed, ArticleDetails(title="First"))
    window._save_in_the_account(ed)
    window._set_article_details(ed, window._article_details_of(ed).with_changes(title="Better"))
    jobs[-1].lands()
    assert window._article_details_of(ed).title == "Better" and ed.document().isModified()

    # While its picture still goes up, it is not taken yet: it goes along.
    window._insert_asset(ed, window._asset_manager.adopt_bytes(picture("teal"), alt="Sea"),
                         alt="Sea")
    window.save()
    window._set_article_details(ed, window._article_details_of(ed).with_changes(title="Best"))
    until(lambda: len(jobs) == 2)
    jobs[-1].lands()
    assert ["title", "Best"] in jobs[-1].inner["tags"] and not ed.document().isModified()


def test_quitting_waits_for_a_draft_and_leaves_its_text_for_the_next_start_if_told_not_to(
        computer, jobs, monkeypatch):
    window = computer("here")
    ed = written(window)
    said = []

    def answers(does):
        def run(alert):
            said.append((alert.title_label.text(), alert.message_label.text()))
            return does()
        monkeypatch.setattr(draft_saves.WaitingAlert, "run", run)
    answers(lambda: jobs[-1].lands())
    assert window._resolve_unsaved_before_closing() is True
    assert not ed.document().isModified() and len(said) == 1

    ed.textCursor().insertText("Later. ")
    answers(lambda: None)                           # Cancel
    assert window._resolve_unsaved_before_closing() is False
    answers(lambda: draft_saves.LEAVE)
    backup = Path(ed._backup.path)
    window.close()
    assert "Later." in json.loads(backup.read_text(encoding="utf-8"))["content"]
    backup.unlink()
    assert said[-1] == ("Saving your draft…",
                        "MyEditor quits by itself once it is saved. If you quit now, your "
                        "text is back the next time you open MyEditor.")


def test_another_accounts_draft_is_never_saved_as_this_ones_without_asking(
        computer, jobs, monkeypatch):
    """The button of the Drafts panel saved it under the account in use."""
    window = computer("here")
    ed = written(window)
    ed._draft_binding.profile_pubkey = "b" * 64
    box, shown = fake_alert(click="Cancel")
    monkeypatch.setattr(alerts, "Alert", box)
    window._drafts_panel.keep_text_requested.emit()
    assert len(shown) == 1 and jobs == [] and ed.document().isModified()
