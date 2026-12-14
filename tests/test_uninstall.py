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

import pytest  # noqa: E402

# The helpers that remove a Mac app, a .deb or an AppImage are shell scripts,
# and the AppImage menu is a Linux file: Windows has the uninstaller instead.
posix_only = pytest.mark.skipif(sys.platform == "win32",
                                reason="macOS and Linux only; Windows has its uninstaller")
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


# -- after quitting ----------------------------------------------------------------

def _settings(tmp_path):
    config = tmp_path / ".config" / "my_editor"
    cache = tmp_path / ".cache" / "my_editor"
    for folder, name in ((config, "settings.json"), (cache, "backup.txt")):
        folder.mkdir(parents=True)
        (folder / name).write_text("x", encoding="utf-8")
    return config, cache


def _run(script):
    subprocess.run(["sh", "-c", script], check=True, timeout=30)


@posix_only
def test_settings_go_to_the_trash_as_one_folder(tmp_path, monkeypatch):
    """The real helper, with a stand-in Trash (the real one would be this
    computer's)."""
    trash = tmp_path / "Trash"
    trash.mkdir()
    monkeypatch.setattr(removal, "trash_command",
                        lambda quoted, mac: f"mv {quoted} {trash}/")
    config, cache = _settings(tmp_path)
    _run(removal.settings_script(str(config), str(cache), mac=True, home=str(tmp_path)))
    box = trash / "MyEditor Settings"
    assert (box / "Settings and accounts" / "settings.json").exists()
    assert (box / "Backups and logs" / "backup.txt").exists()
    assert not config.exists() and not cache.exists()
    assert [p.name for p in tmp_path.iterdir() if p.name.startswith(".myeditor")] == []


@posix_only
def test_settings_the_trash_refuses_go_back_where_they_were(tmp_path, monkeypatch):
    monkeypatch.setattr(removal, "trash_command", lambda quoted, mac: "false")
    config, cache = _settings(tmp_path)
    _run(removal.settings_script(str(config), str(cache), mac=False, home=str(tmp_path)))
    assert (config / "settings.json").exists() and (cache / "backup.txt").exists()
    assert [p.name for p in tmp_path.iterdir() if p.name.startswith(".myeditor")] == []


def test_settings_stay_unless_asked(tmp_path):
    uninstaller = removal.Uninstaller("deb")
    script = uninstaller.script(False, pid=1, home=str(tmp_path))
    assert "pkexec apt-get remove -y my-editor" in script
    assert "MyEditor Settings" not in script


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
    assert "{param:" + removal.FROM_APP.strip("/").split("=")[0] + "|0}') = '1'" in script
    assert "{%USERPROFILE}\\.config\\my_editor" in script


def test_an_install_for_all_users_on_windows_offers_no_settings_choice(monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", os.path.join(os.sep, "Users", "ann", "AppData", "Local"))
    own = os.path.join(os.environ["LOCALAPPDATA"], "Programs", "my-editor", "my-editor.exe")
    shared = os.path.join(os.sep, "Program Files", "MyEditor", "my-editor.exe")
    assert removal.offers_settings_choice("windows_installer", executable=own)
    assert not removal.offers_settings_choice("windows_installer", executable=shared)
    assert removal.offers_settings_choice("macos_app")


# -- where MyEditor runs from --------------------------------------------------------

def test_a_mac_copy_knows_where_it_runs_from():
    exe = "/Contents/MacOS/my-editor"
    assert mac_place("/Applications/MyEditor.app" + exe) == "applications"
    assert mac_place("/Volumes/Install MyEditor/MyEditor.app" + exe) == "disk image"
    assert mac_place("/private/var/folders/x/T/AppTranslocation/AB/d/MyEditor.app"
                     + exe) == "download"


@posix_only
def test_the_appimage_menu_entry_points_at_its_file_and_follows_it(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path))
    monkeypatch.setenv("APPDIR", str(ROOT / "packaging" / "linux"))
    first = str(tmp_path / "Apps" / "my editor.AppImage")
    assert appimage_menu.add(first)
    text = appimage_menu.entry_path().read_text(encoding="utf-8")
    assert f'Exec="{first}" %F' in text and f"TryExec={first}\n" in text
    assert "Icon=my-editor-appimage" in text and "MimeType=" in text
    assert appimage_menu.icon_path().exists()
    moved = str(tmp_path / "my-editor.AppImage")
    appimage_menu.follow(moved)
    assert f"TryExec={moved}\n" in appimage_menu.entry_path().read_text(encoding="utf-8")

    # Uninstall, once MyEditor has quit: the file to the Trash, the entry gone.
    trash = tmp_path / "Trash"
    trash.mkdir()
    Path(moved).write_text("app", encoding="utf-8")
    monkeypatch.setattr(removal, "trash_command", lambda quoted, mac: f"mv {quoted} {trash}/")
    done = subprocess.Popen(["true"])
    done.wait()
    _run(removal.appimage_removal_script(done.pid, moved, ""))
    assert (trash / "my-editor.AppImage").exists() and not Path(moved).exists()
    assert not appimage_menu.is_added() and not appimage_menu.icon_path().exists()
