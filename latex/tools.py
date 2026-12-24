# SPDX-FileCopyrightText: 2026 rinbal
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The LaTeX on this computer, and getting one.

A LaTeX that is there is always used: TeX Live, MacTeX, MiKTeX or
TinyTeX, on the PATH or where each installs itself (an app started from
the Finder does not get the PATH a terminal has).

Where there is none, TinyTeX is installed when a person says so: TeX Live
made small by the makers of R Markdown, about 70 MB, in the person's own
folder and without an administrator. It comes from its releases on GitHub,
each file checked against the SHA-256 GitHub gives for it, and goes where
its own installer puts it, so R Markdown and RStudio find it too. A package
a document needs and TinyTeX lacks comes from CTAN by TeX Live's own
manager (tlmgr), which checks what it downloads.
"""

from __future__ import annotations

import errno
import glob
import itertools
import json
import lzma
import os
import platform
import re
import shutil
import signal
import subprocess
import sys
import tarfile
import tempfile
import urllib.request
from typing import Iterable, List, Optional, Tuple

import rmd_toolchain
import verified_download
from latex import log as latex_log

RELEASES = "https://api.github.com/repos/rstudio/tinytex-releases/releases/latest"
HOSTS = ("api.github.com", "github.com", "objects.githubusercontent.com",
         "release-assets.githubusercontent.com")
# What TinyTeX-1 takes to download and on the disk, on this system (its
# release of December 2026).
DOWNLOAD_MB, INSTALLED_MB = {"win32": (75, 290), "darwin": (67, 230)}.get(sys.platform, (55, 180))
# Where a person can read what it is, and find that file.
HOME_PAGE = "github.com/rstudio/tinytex-releases"


class NoLatex(verified_download.DownloadError):
    """TinyTeX could not be had, or is not what it was."""


class NotReached(verified_download.DownloadError):
    """CTAN could not be reached, or a package not downloaded."""


class OutOfDate(verified_download.DownloadError):
    """This LaTeX is from an earlier year. A TeX Live comes out each spring,
    and CTAN has packages for the newest only."""


# -- finding it ----------------------------------------------------------------------

def tinytex_folder() -> str:
    """Where TinyTeX's own installer puts it (install-bin-unix.sh,
    install-bin-windows.ps1)."""
    home = os.path.expanduser("~")
    if sys.platform == "darwin":
        return os.path.join(home, "Library", "TinyTeX")
    if sys.platform == "win32":
        roaming = os.environ.get("APPDATA", "")
        if not re.fullmatch(r"[!-~]+", roaming):        # TeX needs a plain path
            roaming = os.environ.get("ProgramData", roaming)
        return os.path.join(roaming, "TinyTeX")
    return os.path.join(home, ".TinyTeX")


def _places() -> List[str]:
    """The folders a LaTeX installs its programs in, besides the PATH."""
    if sys.platform == "darwin":
        places = ["/Library/TeX/texbin", "/opt/homebrew/bin", "/usr/local/bin"]
    elif sys.platform == "win32":
        drive = os.environ.get("SystemDrive", "C:")
        places = sorted(glob.glob(f"{drive}\\texlive\\*\\bin\\win*"), reverse=True)
        places += [os.path.join(os.environ.get(name, ""), *folders, "miktex", "bin", "x64")
                   for name, folders in (("LOCALAPPDATA", ("Programs", "MiKTeX")),
                                         ("ProgramFiles", ("MiKTeX",)))]
        places += glob.glob(os.path.join(os.environ.get("APPDATA", ""), "TinyTeX", "bin", "*"))
    else:
        places = sorted(glob.glob("/usr/local/texlive/*/bin/*"), reverse=True) \
            + ["/usr/bin", "/usr/local/bin"]
    return places + sorted(glob.glob(os.path.join(tinytex_folder(), "bin", "*")))


def folder() -> str:
    """The folder of this computer's LaTeX programs; "" for none."""
    found = shutil.which("pdflatex")
    if found:
        return os.path.dirname(found)
    return next((place for place in _places() if shutil.which("pdflatex", path=place)), "")


def program(name: str) -> Optional[str]:
    """The LaTeX program ``name``: beside the others, or on the PATH."""
    return shutil.which(name, path=folder()) or shutil.which(name)


def environment(**more: str) -> dict:
    """The environment LaTeX runs in: the person's own, its programs first
    on the PATH, for they start each other."""
    env = rmd_toolchain.program_environment()
    place = folder()
    if place:
        env["PATH"] = place + os.pathsep + env.get("PATH", "")
    env.update(more)
    return env


def long_lines(engine: str) -> List[str]:
    """What has ``engine`` write a message on one line of its log, however
    long: MiKTeX's programs take an option for it (its LuaLaTeX has none,
    and stops at it), TeX Live's the environment (build.py)."""
    miktex = shutil.which("initexmf", path=folder()) is not None
    return ["-max-print-line=10000"] if miktex and engine != "lualatex" else []


def _run(command: List[str], cancel=None, leave=None, heard=None) -> Tuple[int, str]:
    """Run ``command``: its exit code, and what it said, which ``heard`` is
    told as it goes. ``cancel.is_set()`` stops it, ``leave.is_set()`` lets it
    go on by itself (both raise verified_download.Cancelled)."""
    alone = {"creationflags": subprocess.CREATE_NO_WINDOW} if sys.platform == "win32" \
        else {"start_new_session": True}
    # Into a file: a pipe would break under a program the app has left. Read
    # through a second opening, for the program writes where this one stands.
    with tempfile.NamedTemporaryFile() as said, \
            open(said.name, "rb", opener=_open_again) as written:
        process = subprocess.Popen(
            command, stdout=said, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
            env=environment(), **alone)
        while True:
            try:
                process.wait(timeout=0.2)
                break
            except subprocess.TimeoutExpired:
                if cancel is not None and cancel.is_set():
                    _stop(process)
                    process.wait()
                    raise verified_download.Cancelled() from None
                if leave is not None and leave.is_set():
                    raise verified_download.Cancelled() from None
                if heard is not None:
                    heard(_words(written))
        return process.returncode, _words(written)


def _open_again(path: str, flags: int) -> int:
    """Open a temporary file that is open already (Windows lets only one that
    may delete it, as the first may)."""
    return os.open(path, flags | getattr(os, "O_TEMPORARY", 0))


def _words(written) -> str:
    written.seek(0)
    return written.read().decode("utf-8", "replace").replace("\r\n", "\n")


def _stop(process: subprocess.Popen) -> None:
    """Stop a program with those it started (tlmgr downloads through curl)."""
    if sys.platform == "win32":
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(process.pid)], check=False,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                       creationflags=subprocess.CREATE_NO_WINDOW)
    else:
        os.killpg(process.pid, signal.SIGTERM)


# -- installing it -------------------------------------------------------------------

def _bundle() -> str:
    """The name of TinyTeX's file for this computer, without its version."""
    if sys.platform == "win32":
        return "TinyTeX-1-windows"
    if sys.platform == "darwin":
        return "TinyTeX-1-darwin"
    machine = platform.machine().lower()
    if machine in ("aarch64", "arm64"):
        return "TinyTeX-1-linux-arm64"
    if machine in ("x86_64", "amd64"):
        return "TinyTeX-1-linux-x86_64"
    raise NoLatex(f"no TinyTeX for {machine}")


def can_install() -> bool:
    try:
        return bool(_bundle())
    except NoLatex:
        return False


def _latest() -> Tuple[str, str]:
    """(address, SHA-256) of TinyTeX's latest release for this computer."""
    request = urllib.request.Request(RELEASES, headers={
        "User-Agent": "MyEditor", "Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(request, timeout=30) as response:
        if not verified_download.host_allowed(response.geturl(), HOSTS):
            raise NoLatex("redirected away from the official source")
        release = json.load(response)
    wanted = re.compile(re.escape(_bundle()) + r"-v[\d.]+\.(?:tar\.xz|exe)")
    for asset in release.get("assets", ()):
        kind, _colon, digest = (asset.get("digest") or "").partition(":")
        if wanted.fullmatch(asset.get("name", "")) and kind == "sha256" and digest:
            return asset["browser_download_url"], digest
    raise NoLatex("the latest TinyTeX has no file for this computer")


def install(progress=None, cancel=None) -> None:
    """Download TinyTeX and put it in its place. Raises
    verified_download's errors, and OSError."""
    try:
        _install(progress, cancel)
    except (ValueError, KeyError, EOFError, lzma.LZMAError, tarfile.TarError,
            subprocess.SubprocessError) as problem:
        raise NoLatex(str(problem)) from problem


def _install(progress, cancel) -> None:
    target = tinytex_folder()
    os.makedirs(os.path.dirname(target), exist_ok=True)
    address, sha256 = _latest()
    # Beside its place, so that it is there whole or not at all.
    with tempfile.TemporaryDirectory(prefix=".TinyTeX-", dir=os.path.dirname(target),
                                     ignore_cleanup_errors=True) as work:
        archive = os.path.join(work, address.rsplit("/", 1)[-1])
        verified_download.download(address, archive, hosts=HOSTS, sha256=sha256,
                                   progress=progress, cancel=cancel)
        if progress is not None:
            progress(0, 0)                      # unpacking: how long is not known
        unpacked = os.path.join(work, "unpacked")
        os.makedirs(unpacked)
        if archive.endswith(".exe"):
            # An archive that unpacks itself (7-Zip's), as its installer runs it.
            subprocess.run([archive, "-y"], cwd=unpacked, check=True, timeout=600,
                           stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        else:
            with tarfile.open(archive, "r:xz") as tar:
                tar.extractall(unpacked, filter="tar")
        inside = [os.path.join(unpacked, name) for name in os.listdir(unpacked)]
        if len(inside) != 1 or not glob.glob(os.path.join(inside[0], "bin", "*", "pdflatex*")):
            raise NoLatex("TinyTeX's archive is not laid out as it was")
        if cancel is not None and cancel.is_set():
            raise verified_download.Cancelled()
        older = ""
        if os.path.lexists(target):
            # One of an earlier year, or a folder with no LaTeX in it any
            # more. What else is in it is the person's. (What they added is
            # copied first: when that fails, nothing has changed.)
            _bring_along(target, inside[0])
            older = _free_name(target + "-old")
            os.rename(target, older)
        try:
            os.rename(inside[0], target)
        except OSError:
            if older:
                os.rename(older, target)        # better an old LaTeX than none
            raise
    if not folder():
        raise NoLatex("TinyTeX is there but has no pdflatex that runs")
    if older:
        _list_files()
        _use_fonts(os.path.join(target, _FONTS))
    _manage("postaction", "install", "script", "xetex")      # as its installer does


# Where a LaTeX keeps the fonts a person named to it (updmap-sys --enable
# Map=…), and a line of it.
_FONTS = os.path.join("texmf-config", "web2c", "updmap.cfg")
_FONT_MAP = re.compile(r"^(?:Mixed|Kanji)?Map[ \t]+(\S+)", re.M)


def _bring_along(older: str, newer: str) -> None:
    """Copy the packages and fonts the person added to the LaTeX in the
    folder ``older`` by hand to the one in ``newer``."""
    own = os.path.join(older, "texmf-local")
    if os.path.isdir(own):
        try:
            shutil.copytree(own, os.path.join(newer, "texmf-local"), symlinks=True,
                            dirs_exist_ok=True)
        except shutil.Error as problem:
            path, _to, why = problem.args[0][0]
            raise OSError(errno.EIO, re.sub(r"^\[\w+ \d+\] ", "", str(why)), path) from problem
    if os.path.isfile(os.path.join(older, _FONTS)):
        os.makedirs(os.path.dirname(os.path.join(newer, _FONTS)), exist_ok=True)
        shutil.copyfile(os.path.join(older, _FONTS), os.path.join(newer, _FONTS))


def _use_fonts(named: str) -> None:
    """Have LaTeX use the fonts the person named to the older one in the file
    ``named``. One that came with a package comes with it again: named
    before that, it would keep every other font from being used."""
    if os.path.isfile(named):
        with open(named, encoding="utf-8", errors="surrogateescape") as file:
            text = file.read()
        gone = set(not_there(_FONT_MAP.findall(text)))
        with open(named, "w", encoding="utf-8", errors="surrogateescape") as file:
            # ("#! " is how updmap itself puts one out of use.)
            file.write(_FONT_MAP.sub(lambda line: ("#! " if line[1] in gone else "") + line[0],
                                     text))
    mapper = program("updmap-sys")
    if mapper is not None:
        _run([mapper])


def _free_name(path: str) -> str:
    """``path``, or with a number after it while something has that name."""
    names = itertools.chain([path], (f"{path}-{number}" for number in itertools.count(2)))
    return next(name for name in names if not os.path.lexists(name))


# -- its packages --------------------------------------------------------------------

def _manage(*arguments: str, cancel=None, leave=None, heard=None) -> str:
    """What TeX Live's manager says to ``arguments``."""
    manager = program("tlmgr")
    return "" if manager is None else _run([manager, *arguments], cancel, leave, heard)[1]


def _ask_ctan(*arguments: str, cancel=None, leave=None, heard=None) -> str:
    """The same for what needs CTAN. Raises NotReached and OutOfDate, which
    it is known by its words: on Windows tlmgr is a .bat, and ends well
    whatever happened."""
    said = _manage(*arguments, cancel=cancel, leave=leave, heard=heard)
    if "is older than remote repository" in said:
        raise OutOfDate(said)
    # (It names the archive once it has reached it.)
    if "package repository" not in said or "downloading did not succeed" in said:
        raise NotReached(said)
    return said


def _list_files() -> None:
    """Have LaTeX look again which files there are."""
    lister = program("mktexlsr")
    if lister is not None:
        _run([lister])


def is_tinytex() -> bool:
    """Whether the LaTeX in use is the TinyTeX in its place, which
    :func:`install` can put a new one in."""
    latex = program("pdflatex")
    return latex is not None and os.path.realpath(latex).startswith(
        os.path.realpath(tinytex_folder()) + os.sep)


def can_add_packages() -> bool:
    """Whether this LaTeX is the person's own to add packages to: TinyTeX,
    or a TeX Live in a folder of theirs."""
    latex = program("pdflatex")
    if latex is None or program("tlmgr") is None:
        return False
    # <its folder>/bin/<system>/pdflatex, whatever link on the PATH leads there.
    programs = os.path.dirname(os.path.realpath(latex))
    return os.access(os.path.join(os.path.dirname(os.path.dirname(programs)), "tlpkg"), os.W_OK)


def not_there(names: Iterable[str]) -> List[str]:
    """Those of LaTeX's files ``names`` it does not have, as far as it can
    say."""
    names, find = list(names), program("kpsewhich")
    if not names or find is None:
        return []
    _code, said = _run([find, *names])
    there = {os.path.basename(line.strip()) for line in said.splitlines()}
    return [name for name in names if name not in there]


def packages_with(names: Iterable[str], cancel=None) -> List[str]:
    """The packages of CTAN that hold the files ``names``; a name may be a
    package's own already (hyphen-german, latex.log). Raises NotReached and
    OutOfDate."""
    packages = []
    for name in names:
        if name.startswith("hyphen-") or name == latex_log.OUTLINES:
            packages.append(name)
            continue
        # One search each: tlmgr is a .bat on Windows, whose shell would
        # read the "|" of a pattern for several as a pipe.
        said = _ask_ctan("search", "--global", "--file", f"/{re.escape(name)}$", cancel=cancel)
        package = ""
        for line in said.splitlines():
            if line.endswith(":") and not line.startswith((" ", "\t")):
                package = line[:-1].split(".")[0]    # (for one system: "biber.x86_64-linux")
            elif package and os.path.basename(line.strip()) == name:
                packages.append(package)
                break
    return list(dict.fromkeys(packages))


# "[2/6, 00:01/04:09] install: cleveref [28k]": that many are in place, with
# those they need. (Said once a package is downloaded, not as it begins.)
_IN_PLACE = re.compile(r"^\[ *(\d+)/(\d+),[^\]\n]*\] (?:re)?install: ", re.M)


def add_packages(packages: List[str], leave=None, progress=None) -> None:
    """Install ``packages`` from CTAN, those of them it has, telling
    ``progress(done, total)`` how many are in place. Raises NotReached when
    one could not be downloaded, and OutOfDate.

    Nothing stops it: between a package's files and the lists and formats
    made of them, LaTeX would lack its fonts for good. Quitting the app
    (``leave.is_set()``) leaves it to end by itself."""
    told = None

    def heard(said: str) -> None:
        nonlocal told
        lines = _IN_PLACE.findall(said)
        if lines and lines[-1] != told and progress is not None:
            told = lines[-1]
            progress(*map(int, told))

    if "update --self" in _ask_ctan("install", *packages, leave=leave, heard=heard):
        # The manager asks to be updated itself first.
        _ask_ctan("update", "--self", leave=leave)
        _ask_ctan("install", *packages, leave=leave, heard=heard)
