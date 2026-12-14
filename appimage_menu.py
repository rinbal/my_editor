#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 rinbal
# SPDX-License-Identifier: AGPL-3.0-or-later
"""MyEditor in the applications menu, for the AppImage.

The .deb puts MyEditor in the menu when it installs. An AppImage is one
file that runs where it is, so on its first start MyEditor offers once to
add itself (MainWindow._offer_appimage_menu). The entry is a desktop file
in ~/.local/share/applications, where every desktop looks for the apps of
one person, and the icon goes beside the other apps' icons:

    ~/.local/share/applications/my-editor-appimage.desktop
    ~/.local/share/icons/hicolor/256x256/apps/my-editor-appimage.png

Both have names of their own, so they never clash with the .deb's entry.
The entry points at the file: when the file moves, the next start from the
new place points it there (follow). Its TryExec hides it from the menu
while the file is gone. Help > Uninstall MyEditor… removes both
(removal.appimage_removal_script).

The entry is the AppImage's own my-editor.desktop (the one the .deb
installs), with Exec and Icon pointing here, so the menu shows the same
name, comment and file types either way.
"""

import os
from pathlib import Path

from atomic_file import write_text
from resources import resource_path

ENTRY_NAME = "my-editor-appimage.desktop"
ICON_NAME = "my-editor-appimage"

# Used when the AppImage's own desktop file can't be read.
_FALLBACK = """[Desktop Entry]
Type=Application
Name=MyEditor
Exec=my-editor %F
Icon=my-editor
Terminal=false
Categories=Office;TextEditor;Utility;
StartupWMClass=my-editor
"""


def _data_home() -> Path:
    return Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share")


def entry_path() -> Path:
    return _data_home() / "applications" / ENTRY_NAME


def icon_path() -> Path:
    return _data_home() / "icons" / "hicolor" / "256x256" / "apps" / f"{ICON_NAME}.png"


def is_added() -> bool:
    return entry_path().exists()


def _quoted(path: str) -> str:
    """A path as a desktop file's Exec line wants it. The specification
    reads the line twice: first as a string (a backslash written as two),
    then as a command line, where a quoted argument escapes four
    characters. And % starts a field code, so a real one is written %%."""
    for char in ("\\", '"', "`", "$"):
        path = path.replace(char, "\\" + char)
    return '"' + path.replace("\\", "\\\\").replace("%", "%%") + '"'


def _string(value: str) -> str:
    """A plain string value (TryExec): only the backslash is escaped."""
    return value.replace("\\", "\\\\")


def entry_text(appimage: str, template: str = None) -> str:
    """The desktop entry for the AppImage at ``appimage``."""
    if template is None:
        template = _template()
    lines = []
    for line in template.splitlines():
        key = line.split("=", 1)[0].strip()
        if key == "Exec":
            line = f"Exec={_quoted(appimage)} %F"
            lines.append(line)
            lines.append(f"TryExec={_string(appimage)}")
            continue
        if key == "TryExec":
            continue
        if key == "Icon":
            line = f"Icon={ICON_NAME}"
        lines.append(line)
    return "\n".join(lines) + "\n"


def _template() -> str:
    appdir = os.environ.get("APPDIR", "")
    try:
        return Path(appdir, "my-editor.desktop").read_text(encoding="utf-8") if appdir \
            else _FALLBACK
    except OSError:
        return _FALLBACK


def add(appimage: str) -> bool:
    """Put MyEditor in the menu. False when the files couldn't be written."""
    try:
        icon = icon_path()
        icon.parent.mkdir(parents=True, exist_ok=True)
        icon.write_bytes(Path(resource_path("packaging/icons/icon-256.png")).read_bytes())
        entry = entry_path()
        entry.parent.mkdir(parents=True, exist_ok=True)
        write_text(str(entry), entry_text(appimage))
    except OSError:
        return False
    return True


def follow(appimage: str) -> None:
    """Point the menu entry at ``appimage`` when the file has moved."""
    entry = entry_path()
    try:
        current = entry.read_text(encoding="utf-8")
    except OSError:
        return
    if f"TryExec={_string(appimage)}\n" not in current:
        try:
            write_text(str(entry), entry_text(appimage))
        except OSError:
            pass
