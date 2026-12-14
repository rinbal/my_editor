# SPDX-FileCopyrightText: 2026 rinbal
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Removing MyEditor, and the two hints about where it was installed.

What must hold:

  Help > Uninstall MyEditor… asks first. Cancel changes nothing; Uninstall
  asks about unsaved work once, removes this copy and closes the window
  without asking again.

  Settings go only when the box was ticked, and only after MyEditor has
  quit: on a Mac into the Trash as one folder, "MyEditor Settings".

  The warning about private keys names exactly the accounts whose key is
  kept on this computer.

  The Windows uninstaller and MyEditor agree on the running mark, the note
  and the folders (packaging/windows/installer.iss).

  A Mac copy knows when it runs from the disk image or from where it was
  downloaded; an AppImage's menu entry points at its file and follows it.

The window tests run in a child process with a home folder of their own
(tests/app_process.py): the app writes its settings there.
"""

import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import appimage_menu  # noqa: E402
import removal  # noqa: E402
from tests.app_process import run_window_script  # noqa: E402
from updater import mac_place  # noqa: E402

PRELUDE = r"""
import json, os, sys
sys.path.insert(0, sys.argv[1])
os.environ["QT_QPA_PLATFORM"] = "offscreen"
from PySide6.QtWidgets import QApplication
app = QApplication(sys.argv[:1])
import main_window, removal

home = os.environ["HOME"]
result = {"save_questions": 0, "started": []}

def save_question(*args, **kw):
    result["save_questions"] += 1
    return "discard"

main_window._ask_save_changes = save_question
main_window.detect_install_kind = lambda: "macos_app"
removal.removes_itself = lambda kind, **kw: True

class FakeUninstaller(removal.Uninstaller):
    def start(self, delete_settings):
        result["started"].append(delete_settings)
        self.removed.emit()

removal.Uninstaller = FakeUninstaller

w = main_window.MainWindow()
w.show()
w.current_editor().insertPlainText("unsaved words")
"""


def _window(tmp_path, body: str) -> dict:
    return run_window_script(PRELUDE + body + '\nprint("RESULT " + json.dumps(result))\n',
                             tmp_path)


def test_cancel_changes_nothing(tmp_path):
    r = _window(tmp_path, r"""
main_window.ask_with_checkbox = lambda *a, **kw: ("cancel", True)
w._uninstall()
result["visible"] = w.isVisible()
""")
    assert r == {"save_questions": 0, "started": [], "visible": True}


def test_uninstall_asks_about_unsaved_work_once_then_closes(tmp_path):
    r = _window(tmp_path, r"""
main_window.ask_with_checkbox = lambda *a, **kw: ("uninstall", True)
w._uninstall()
result["visible"] = w.isVisible()
""")
    assert r == {"save_questions": 1, "started": [True], "visible": False}


def test_a_window_left_open_looks_for_updates_every_hour(tmp_path):
    r = _window(tmp_path, r"""
result["timer"] = [w._update_check_timer.isActive(), w._update_check_timer.interval()]
""")
    assert r["timer"] == [True, 60 * 60 * 1000]


# -- settings after quit -----------------------------------------------------------

def _finished_pid() -> int:
    child = subprocess.Popen(["true"])
    child.wait()
    return child.pid


def test_settings_go_to_the_trash_as_one_folder_after_quitting(tmp_path):
    config = tmp_path / ".config" / "my_editor"
    cache = tmp_path / ".cache" / "my_editor"
    for folder, name in ((config, "settings.json"), (cache, "backup.txt")):
        folder.mkdir(parents=True)
        (folder / name).write_text("x")
    for _ in range(2):
        config.mkdir(parents=True, exist_ok=True)
        script = removal.settings_cleanup_script(
            _finished_pid(), str(config), str(cache), mac=True, home=str(tmp_path))
        subprocess.run(["sh", "-c", script], check=True, timeout=30)
    trash = tmp_path / ".Trash"
    assert sorted(p.name for p in trash.iterdir()) == ["MyEditor Settings",
                                                       "MyEditor Settings 2"]
    first = trash / "MyEditor Settings"
    assert (first / "Settings and accounts" / "settings.json").exists()
    assert (first / "Backups and logs" / "backup.txt").exists()
    assert not config.exists() and not cache.exists()
    assert [p.name for p in tmp_path.iterdir() if p.name.startswith(".myeditor")] == []


# -- the words ---------------------------------------------------------------------

def test_the_key_warning_names_only_accounts_whose_key_is_here():
    def profile(name, key, local=True):
        return SimpleNamespace(display_name=name, user_pubkey=key, is_local=local,
                               npub_short=lambda: "npub1…")
    profiles = [profile("Alice", "a"), profile("Bob", "b", local=False),
                profile("", "c"), profile("Dora", "d")]
    vault = SimpleNamespace(has=lambda key: key in {"a", "b", "c"})
    assert removal.accounts_with_saved_keys(profiles, vault) == ["Alice", "npub1…"]


def test_the_windows_uninstaller_agrees_with_myeditor():
    script = (ROOT / "packaging" / "windows" / "installer.iss").read_text(encoding="utf-8-sig")
    assert f"RunningMark = '{removal.RUNNING_MARK}'" in script
    assert f"NoteFile = '\\.cache\\my_editor\\{removal.WINDOWS_NOTE}'" in script
    assert f"= '{removal.DELETE_SETTINGS}'" in script
    assert "{%USERPROFILE}\\.config\\my_editor" in script


# -- where MyEditor runs from --------------------------------------------------------

def test_a_mac_copy_knows_where_it_runs_from():
    exe = "/Contents/MacOS/my-editor"
    assert mac_place("/Applications/MyEditor.app" + exe) == "applications"
    assert mac_place("/Volumes/Install MyEditor/MyEditor.app" + exe) == "disk image"
    assert mac_place("/private/var/folders/x/T/AppTranslocation/AB/d/MyEditor.app"
                     + exe) == "download"


def test_the_appimage_menu_entry_points_at_its_file_and_follows_it(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path))
    monkeypatch.setenv("APPDIR", str(ROOT / "packaging" / "linux"))
    first = str(tmp_path / "Apps" / "my editor.AppImage")
    assert appimage_menu.add(first)
    text = appimage_menu.entry_path().read_text()
    assert f'Exec="{first}" %F' in text and f"TryExec={first}\n" in text
    assert "Icon=my-editor-appimage" in text and "MimeType=" in text
    assert appimage_menu.icon_path().exists()
    moved = str(tmp_path / "my-editor.AppImage")
    appimage_menu.follow(moved)
    assert f"TryExec={moved}\n" in appimage_menu.entry_path().read_text()
    appimage_menu.remove()
    assert not appimage_menu.is_added() and not appimage_menu.icon_path().exists()
