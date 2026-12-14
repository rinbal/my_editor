# Packaging

One-click installers for MyEditor, built with PyInstaller plus a
per-OS wrapper. End users get instructions in [`docs/use/install.md`](../docs/use/install.md).

```
packaging/
  my_editor.spec        shared PyInstaller spec (all platforms)
  icons/                app icons + make_icons.py generator
  windows/installer.iss Inno Setup installer wizard
  macos/                build_dmg.sh + the styled drag-to-Applications background
  linux/                AppRun, .desktop, build_appimage.sh, build_deb.sh
  site/build_site.py    builds the install guide (site/) for GitHub Pages
```

Installer file names follow one pattern per platform, and `release_assets.py`
maps them to keys that the in-app updater and the install guide share. Rename
an installer there too, or both will stop finding it.

Each platform gives users the pattern they expect: a click-through wizard on
Windows, a styled drag-to-Applications disk image on macOS, and a double-click
`.deb` on Debian/Ubuntu (with the portable AppImage as the any-distro fallback).

## How a release happens

Stable releases come from `main` with `release.sh`. Betas are tagged on `dev`
with `release-beta.sh` (see [Beta releases](#beta-releases)).

For a stable release the whole flow is one command. Follow
[`docs/develop/release-process.md`](../docs/develop/release-process.md) (it writes the release notes), then run:

```bash
bash packaging/release.sh <version>     # for example: packaging/release.sh 3.0
```

That script bumps `APP_VERSION` in `constants.py`, commits it, pushes the code to
`main`, and pushes the tag `v<version>`. Pushing the tag triggers
`.github/workflows/build-installers.yml`, which builds Windows, macOS (arm64 +
Intel) and Linux and publishes a GitHub Release that uses
`docs/releases/v<version>.md` as the body and attaches every platform installer
as assets. Nothing is built locally (each installer can only be built on its own OS).
Once the release is out, the workflow dispatches `install-guide.yml`, which
redeploys the [install guide](../docs/develop/install-guide.md) so its download buttons
point at the new files.

Use the **Run workflow** button on the Actions tab (workflow_dispatch) to build
without tagging; it uploads the installers as artifacts but does not publish a
release.

## Beta releases

A beta is a preview of the next version for people who want to try it. Set
`APP_VERSION` on `dev` to the plain version it previews (`4.0.0`, without
`-beta1`), try a build with **Run workflow** on `dev`, then run:

```bash
packaging/release-beta.sh 4.0.0-beta1             # what origin/dev holds now
packaging/release-beta.sh 4.0.0-beta1 <commit>    # exactly the commit you tried
```

The script changes no branch and no file, so open changes in your working tree
do not matter. It checks that the version has the form `x.y.z-betaN`, that the
commit is on `origin/dev`, that its `APP_VERSION` is `x.y.z`, that its workflow
publishes betas as pre-releases and that the tag is new. Then it shows the
commit, asks, and pushes only the tag (`--yes` skips the question). Never use
`release.sh` for a beta: it pushes to `main`.

The workflow publishes a tag with `-beta` as a **pre-release** that never
becomes "Latest". The app's update check and the install guide read the latest
release, so nobody on a stable version is offered the beta, and the guide is not
refreshed. GitHub writes the list of changes, unless
`docs/releases/v<version>-betaN.md` exists.

What testers should know:

- A beta is the normal MyEditor with the same settings and files. On Windows and
  macOS and as a `.deb` it replaces the stable version; an AppImage is a file of
  its own beside the old one.
- All betas of one version carry the same `APP_VERSION`, so none is offered as
  an update to another. Testers download the next one themselves, and install a
  newer `.deb` with `sudo apt install --reinstall ./<file>.deb`.
- Give the final release the next patch number (4.0.1 after the betas of
  4.0.0). Only a higher version is offered to beta testers as an update.

## Building locally

Each OS can only build its own installer (no cross-compiling).

A release installs exactly what `packaging/requirements-build.lock` names
(every package at one version, checked against its hash), so two builds of
the same commit ship the same libraries. It installs wheels only: a package
compiled on the build machine links against whatever libraries are there,
and the app bundle may not load it. Do the same locally:

```bash
pip install --require-hashes --only-binary :all: -r packaging/requirements-build.lock
pip install pillow      # only needed to regenerate icons/background
```

Common first step on every OS:

```bash
pyinstaller --noconfirm packaging/my_editor.spec
```

The spec includes QtMultimedia and QtMultimediaWidgets for local playback
and video thumbnails. PyInstaller's Qt hooks collect the multimedia
plugins and the FFmpeg libraries shipped with PySide6. QtWebEngine remains
excluded. Check native playback in each platform's built app when changing
Qt or PyInstaller versions; a decoder unavailable on a computer is reported
in Quick Look with Save As as the fallback.

Linux needs `libpulse0` for QtMultimedia to load, even without an audio
server. Both Linux workflows install it before Python tests or packaging,
and the Debian package declares it as a runtime dependency.

Then:

- **macOS:** `packaging/macos/build_dmg.sh` -> `dist/my-editor-<ver>-macos-<arch>.dmg`
  (installs `dmgbuild` on demand to lay out the drag-to-Applications window)
- **Linux:** `packaging/linux/build_appimage.sh` -> `dist/my-editor-<ver>-linux-<arch>.AppImage`
  and `packaging/linux/build_deb.sh` -> `dist/my-editor_<ver>_<arch>.deb`
- **Windows:** install [Inno Setup](https://jrsoftware.org/isinfo.php), then
  `iscc /DMyAppVersion=<ver> packaging\windows\installer.iss`
  -> `dist\my-editor-<ver>-windows-setup.exe`

## Exact versions (lock files)

`requirements.txt` says which versions the app works with;
`packaging/requirements-build.lock` (release builds) and
`packaging/requirements-test.lock` (the test workflow) say which ones are
used, for Windows, macOS and Linux alike, with hashes. They are compiled from
`packaging/requirements-*.in` with [uv](https://docs.astral.sh/uv/). After
adding or changing a requirement, or to move to newer versions on purpose
(add `--upgrade`):

```bash
uv pip compile packaging/requirements-build.in --universal --python-version 3.12 \
    --generate-hashes -o packaging/requirements-build.lock
uv pip compile packaging/requirements-test.in --universal --python-version 3.12 \
    --generate-hashes -o packaging/requirements-test.lock
```

`tests/test_dependency_locks.py` fails when a requirement is missing from a
lock file.

Every package in the build lock needs a wheel for each system the
installers are built on. When a new version drops one, hold that system
back in `requirements.txt` with an environment marker, as is done for
cryptography on Intel Macs (from 49 on it ships macOS wheels for Apple
Silicon only), and compile the locks again.

## Regenerating icons

Edit the design in `icons/make_icons.py` (or drop in your own master `icon.png`)
and run:

```bash
python packaging/icons/make_icons.py
```

The committed `icon.ico` / `icon.icns` / `icon-256.png` are what the build uses;
`.icns` is only regenerated on macOS (needs `iconutil`).

## Regenerating the macOS DMG background

The drag-to-Applications background (`macos/dmg_background.png` plus the Retina
`macos/dmg_background.tiff`) is committed and used as-is by the build. To change
it, edit `macos/make_dmg_background.py` and regenerate on a Mac (needs Pillow;
`tiffutil` ships with macOS):

```bash
python packaging/macos/make_dmg_background.py
```

Keep the icon centers in the generator in sync with `icon_locations` in
`macos/dmg_settings.py` so the arrow lines up with the two icons.

## Notes

- The build is **unsigned**. To remove the OS security prompts later, add Apple
  notarization to the macOS job and an Authenticode signing step to the Windows
  job; nothing else in the pipeline changes.
- The macOS DMG window is styled by `dmgbuild`, which writes the Finder layout
  directly into the image's `.DS_Store`. It needs no GUI/Finder session, so it
  works on the headless CI runner (plain `hdiutil` could not style the window).
- The Windows installer and its uninstaller speak English and German, picked
  from the Windows language. `installer.iss` is saved as UTF-8 with a byte
  order mark, which Inno Setup needs for the German text.
- Removing MyEditor (Help > Uninstall MyEditor…, `removal.py`): on Windows the
  app starts its own uninstaller with `/FROMMYEDITOR=1` and closes. The
  uninstaller then waits (up to a minute) while MyEditor's running mark
  exists, reads the app's answer about the settings from a note in
  `~/.cache/my_editor`, and asks nothing more. Started any other way, it asks
  at the end (No is the default; a silent uninstall keeps the settings). An
  install for all users never touches settings. The mark, the parameter, the
  note and the folders are named in both files; `tests/test_uninstall.py`
  checks they agree. The German custom messages say "Sie", as Inno's own
  German texts do. On macOS and Linux a small helper removes the app once
  MyEditor has quit; if the Trash refuses, nothing is deleted and MyEditor
  opens again to say so.
- The AppImage offers once to add itself to the applications menu
  (`appimage_menu.py`), from its own `my-editor.desktop`.
- The Linux `.deb` installs the app under `/opt/my-editor`, symlinks
  `/usr/bin/my-editor` onto `PATH`, adds the menu launcher and icon, and declares
  the Qt runtime libraries as dependencies so `apt` pulls them in automatically.
- Spell checking uses each system's own checker (see [`docs/develop/spelling.md`](../docs/develop/spelling.md)).
  macOS needs `rubicon-objc` (pure Python, in the bundle); Windows needs nothing;
  on Linux the system's Enchant is used and never bundled, and the `.deb`
  recommends `libenchant-2-2`, which brings an English dictionary.
- QtWebEngine is excluded in the spec (the app does not use it), which keeps
  bundles around 100-200 MB instead of 500 MB+.
- macOS double-click file association via Finder is handled by the app itself:
  `EditorApplication` in `main.py` catches `QFileOpenEvent`, so no
  `argv_emulation` is needed or wanted.
