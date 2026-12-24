# SPDX-FileCopyrightText: 2026 rinbal
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The alert that offers a LaTeX where the computer has none
(download_alert.py): what it is, how much, and that the packages a
document needs come later the same way. Said once for both, so no document
asks again for each of its packages. Where it comes from, where it goes and
how to be rid of it stand under Show Details."""

from __future__ import annotations

import os
from typing import Callable

from download_alert import INSTALLED, DownloadAlert  # noqa: F401  (its value)
from i18n import _
from latex import tools


def _details() -> str:
    folder = tools.tinytex_folder()
    said = [_("From: {address}").format(address=tools.HOME_PAGE),
            _("Checked against the fingerprint (SHA-256) published there"),
            _("Into: {folder}").format(folder=folder),
            _("On the disk: about {size} MB").format(size=tools.INSTALLED_MB)]
    if os.path.lexists(folder):
        said.append(_("The LaTeX in this folder now stays beside it, as TinyTeX-old."))
    return "\n".join([*said, "", _("To remove it, delete that folder.")])


class SetupAlert(DownloadAlert):
    """Offers TinyTeX and installs it. Its value: INSTALLED, or NOT_NOW."""

    def __init__(self, parent, *, install: Callable = tools.install):
        super().__init__(
            parent, title=_("Set up LaTeX on this computer?"),
            message=_("To make a PDF, MyEditor needs LaTeX. It can download TinyTeX, a small "
                      "LaTeX (about {size} MB), from its makers. Packages your documents need "
                      "are added from CTAN, LaTeX’s public archive. Your documents never leave "
                      "this computer.").format(size=tools.DOWNLOAD_MB),
            details=_details(), downloading=_("Setting up LaTeX…"),
            not_as_published=_("LaTeX couldn’t be set up. Try again later, or install TeX Live "
                               "from tug.org/texlive: MyEditor finds it by itself."),
            install=install)
