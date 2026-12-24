# SPDX-FileCopyrightText: 2026 rinbal
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The import in the real window: the question first, then one tab, the
websites in the sidebar, and an account only for the drafts."""

import json
import os
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent

SCRIPT = r"""
import json, os, sys, tempfile
sys.path.insert(0, sys.argv[1])
os.environ["QT_QPA_PLATFORM"] = "offscreen"
from types import SimpleNamespace
from PySide6.QtWidgets import QApplication
app = QApplication(sys.argv[:1])
import main_window
from tests.test_imports_controller import FEED
from tests.test_imports_files import WXR
from tests.imports_fakes import make_item

w = main_window.MainWindow()
w.resize(1200, 800)
w.show()
def spin():
    for _ in range(12):
        app.processEvents()
spin()
host, imports, r = w._imports_host, w._imports, {}
enabled = lambda name: w.commands.action(name).isEnabled()

# Without an account the question comes first, and leaving it leaves nothing.
w.act_nostr_imports.trigger(); spin()
r["asked"] = [host.sheet is not None, host.tab is None, imports.guest]
host.sheet.reject(); spin()
r["left"] = [host.sheet is None, host.tab is None, imports.guest]

# A file answers it: its posts open in a tab of the window.
path = os.path.join(tempfile.mkdtemp(), "blog.xml")
open(path, "w", encoding="utf-8").write(WXR)
bold = enabled("format.bold")
w.act_nostr_imports.trigger(); spin()
host.sheet.read(path)
for _ in range(200):
    if host.tab is not None:
        break
    spin(); app.thread().msleep(10)
tab = host.tab
r["tab"] = [w.tabs.tabText(w.tabs.currentIndex()), w.tabs.currentWidget() is tab,
            tab.list_title.title(), len(tab.posts.model_.checked()), w.windowTitle()]
r["dimmed"] = [bold, enabled("format.bold"), enabled("file.save"), enabled("edit.select_all"),
               enabled("search.find")]
r["session"] = w._tab_file_path(tab)
r["keys"] = w._pane_focus_target(w._editor_side) is tab

# Chosen again, it is the same tab, and the other tabs get their commands back.
w.tabs.setCurrentIndex(0); spin()
r["bold_again"] = enabled("format.bold")
r["not_in_front"] = host.in_front() is None
count = w.tabs.count()
w.act_nostr_imports.trigger(); spin()
r["one_tab"] = [w.tabs.count() == count, w.tabs.currentWidget() is tab]

# Drafts need a name; the account that comes finds the ticks still there.
asked = []
w._with_account = lambda then, **_kw: asked.append(then)
tab.create_drafts()
r["needs_account"] = len(asked)
imports.follow(FEED, "Kitchen Paper")
r["guest_sidebar"] = len(host._sidebar._websites)
person = SimpleNamespace(user_pubkey="ab" * 32, bunker_relays=[], display_name="Ada",
                         signer="local", is_local=True)
imports.account_changed(person); spin()
r["kept"] = [host.tab is tab, tab.list_title.title(), len(tab.posts.model_.checked())]
r["sidebar"] = [row.title for row in host._sidebar._websites]
host._sidebar.website_chosen.emit(imports.sources()[0].key); spin()
r["website"] = [tab.list_title.title(), host._sidebar.shown_website() == imports.sources()[0].key]
w.tabs.setCurrentIndex(0); spin()
r["mark_gone"] = host._sidebar.shown_website()

# Another account's tab goes; closing it is asked nothing.
imports.account_changed(None); spin()
r["account_gone"] = [host.tab is None, w.tabs.count() == count - 1]
print(json.dumps(r))
sys.stdout.flush()
os._exit(0)
"""


def test_the_import_in_the_window(tmp_path):
    env = dict(os.environ, HOME=str(tmp_path), XDG_CONFIG_HOME=str(tmp_path / "config"),
               XDG_DATA_HOME=str(tmp_path / "data"), APPDATA=str(tmp_path / "appdata"),
               LOCALAPPDATA=str(tmp_path / "local"), QT_QPA_PLATFORM="offscreen")
    done = subprocess.run([sys.executable, "-c", SCRIPT, str(REPO)], capture_output=True,
                          text=True, env=env, timeout=120, cwd=str(REPO))
    assert done.returncode == 0, done.stderr[-3000:]
    r = json.loads(done.stdout.strip().splitlines()[-1])
    assert r["asked"] == [True, True, True]
    assert r["left"] == [True, True, False]
    assert r["tab"][:4] == ["Import", True, "blog.xml", 2]
    assert r["tab"][4].startswith("Import")
    assert r["dimmed"] == [True, False, False, True, True]
    assert r["session"] is None and r["keys"]
    assert r["bold_again"] and r["not_in_front"]
    assert r["one_tab"] == [True, True]
    assert r["needs_account"] == 1 and r["guest_sidebar"] == 0
    assert r["kept"] == [True, "blog.xml", 2]
    assert r["sidebar"] == ["Kitchen Paper"]
    assert r["website"] == ["Kitchen Paper", True]
    assert r["mark_gone"] == ""
    assert r["account_gone"] == [True, True]
