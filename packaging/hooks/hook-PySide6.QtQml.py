# SPDX-FileCopyrightText: 2026 rinbal
# SPDX-License-Identifier: AGPL-3.0-or-later
"""QtQml for its JavaScript engine alone (formulas/engine.py).

PyInstaller's own hook brings every QML module along, and with them Qt
Quick and its libraries, for windows written in QML. The app has none.
"""

from PyInstaller.utils.hooks.qt import add_qt6_dependencies

hiddenimports, binaries, datas = add_qt6_dependencies(__file__)
