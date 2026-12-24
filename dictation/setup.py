# SPDX-FileCopyrightText: 2026 rinbal
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The alert that offers dictation on this computer, and downloads its
speech model when the person chooses to (models.py): what it needs and how
much, that it works without the internet afterwards, and that the voice
never leaves the computer (download_alert.py)."""

from __future__ import annotations

import functools
from typing import Callable

from download_alert import INSTALLED, NOT_NOW, DownloadAlert  # noqa: F401  (its value)
from i18n import _

from . import models


def size_text(size: int) -> str:
    """A download's size, in megabytes as the system counts them."""
    return _("{size} MB").format(size=round(size / 1_000_000))


class SetupAlert(DownloadAlert):
    """Offers ``model`` and downloads it with ``install`` (models.install).
    Its value: INSTALLED, or NOT_NOW."""

    def __init__(self, parent, model: models.Model, *, install: Callable = models.install):
        super().__init__(
            parent, title=_("Dictate on this computer?"),
            message=_("To write what you say, MyEditor needs a speech model ({size}). It is "
                      "downloaded once and then works without the internet. Your voice never "
                      "leaves this computer.").format(size=size_text(models.download_size(model))),
            downloading=_("Downloading the speech model…"),
            not_as_published=_("The downloaded model didn’t match the one published, so it "
                               "wasn’t kept. Try again."),
            install=functools.partial(install, model))
