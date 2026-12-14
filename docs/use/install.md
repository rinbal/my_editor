# Install MyEditor

Pick your system, download one file, and open it. MyEditor is not yet signed
with a paid certificate, so your computer shows a one-time safety prompt the
first time. Each guide below walks you through it. After that, MyEditor opens
with a normal double-click.

The easiest way is the
**[step-by-step install guide](https://rinbal.github.io/my_editor/install/)**.
It picks the right file for your computer and shows every prompt with a picture
of what you will see. The same steps follow here as text. All downloads are
also on the [Releases page](https://github.com/rinbal/my_editor/releases/latest).

---

## Windows

1. Download **`my-editor-x.y.z-windows-setup.exe`**.
2. Double-click it. If a blue **"Windows protected your PC"** box appears, click
   **More info**, then **Run anyway**.
3. Click through the installer. It installs for you only and never asks for an
   administrator password. It speaks English or German, following your Windows
   language.

MyEditor launches when it finishes. You will also find it in the Start Menu and
on your desktop.

---

## macOS

1. Download **`my-editor-x.y.z-macos-arm64.dmg`**. On a Mac with an Intel
   processor, use the **`-macos-x86_64`** file.
2. Open the file. In the window that appears, drag the **MyEditor** icon onto
   the **Applications** folder, following the arrow.
3. Open your **Applications** folder and double-click MyEditor. macOS says it
   can't verify the app. Click **Done**, not Move to Trash.
4. Open **System Settings > Privacy & Security** and scroll down to
   **Security**. Click **Open Anyway** next to the message about MyEditor.
5. macOS asks one last time. Click **Open Anyway**, then use Touch ID or enter
   your login password.

Done. MyEditor now opens with a normal double-click. Eject the **Install
MyEditor** disk in the Finder sidebar and move the downloaded file to the Trash.

> Opened MyEditor straight from the disk image, or from your Downloads folder?
> It tells you so when it starts: drag it into **Applications** and open it
> from there, so it stays after you eject the disk and can update itself.

> The **Open Anyway** button appears for about an hour after step 3. If it is
> gone, do step 3 again.

> On macOS 14 Sonoma or older: right-click MyEditor in Applications, choose
> **Open**, then click **Open** in the message. macOS 15 removed this shortcut.

> Says "damaged and can't be opened"? Download MyEditor again first. If the
> message stays, open the **Terminal** app, paste this line, press Return, then
> open MyEditor again:
> `xattr -dr com.apple.quarantine "/Applications/MyEditor.app"`

> Apple silicon or Intel? Apple menu > **About This Mac**. A **Chip** line
> (Apple M1 or newer) uses the **arm64** file; a **Processor** line (Intel)
> uses the **x86_64** file.

---

## Linux

**Ubuntu, Debian, Mint, or Pop!_OS (easiest):**

1. Download **`my-editor_x.y.z_amd64.deb`**.
2. Double-click it, then click **Install** (it may ask for your password).
3. Open MyEditor from your applications menu.

Everything it needs is installed for you.

**Any other distribution:**

1. Download **`my-editor-x.y.z-linux-x86_64.AppImage`**.
2. Make it executable: right-click > **Properties** > **Permissions** > tick
   **Allow executing file as program** (or run `chmod +x my-editor-*.AppImage`).
3. Double-click it to run.

This one file is the whole app, so keep it somewhere handy. The first time it
opens, MyEditor offers to add itself to your applications menu. If you move the
file later, the menu entry follows it.

> AppImage will not start? Install one common library:
> `sudo apt install libxcb-cursor0`. The `.deb` above pulls it in for you.

---

## Updating

When a newer version is out, a small **Update Available** button shows at the
end of the toolbar. MyEditor looks once a day, also when it stays open for
days. Click it to open **Software Update**, which lists the steps
for the way you installed MyEditor. You can also check any time from
**Help > Check for Updates…**.

Software Update shows what's new in the release, then, for most installs,
updates in place when you click **Install Update**:

- **Windows, the AppImage, macOS and the `.deb`:** MyEditor downloads the
  update, checks it against the fingerprint (SHA-256) GitHub published for
  it, closes, and opens again on the new version. On macOS it first copies
  the new app next to the old one and checks its signature; with the `.deb`,
  your system asks for your password before anything is installed.
- **Every open tab comes back** after the restart, in the same order, with
  its cursor position, its Nostr draft link, and any changes you hadn't
  saved yet, so there is nothing to save first. Only if MyEditor can't keep
  a copy of a document (for example because the disk is full) does it ask
  whether to save that document before it closes.
- Afterwards the same button says **What’s New** and shows the release
  notes of the version you're using now.

When MyEditor can't replace itself (for example a Mac app that was never
moved out of the Downloads folder, or a folder you can't write to),
Software Update lists the same steps as installing instead. Click **Open
Update Guide** to follow them in the
[install guide](https://rinbal.github.io/my_editor/install/), opened for your
system and in update mode. If an update ever doesn't install, MyEditor says
so when it opens again, with your documents still open.

In Software Update, **Later** closes the window and leaves the button where
it is; **Skip This Version** hides it until the next release. Your notes and
settings carry over across updates.

---

## Removing MyEditor

Choose **Help > Uninstall MyEditor…** and click **Uninstall**. MyEditor closes
and removes itself the way your system removes apps:

- **Windows:** its own uninstaller runs, the one **Settings > Apps** uses.
- **macOS:** MyEditor moves to the Trash.
- **`.deb`:** your computer asks for your password, then removes it.
- **AppImage:** the file, and its menu entry, move to the Trash.

Your documents are never touched: they stay wherever you saved them.

MyEditor keeps your settings, saved accounts and backups, so installing it
again brings everything back. To delete them too, tick **Also delete my
settings** before you click Uninstall. On a Mac and on Linux
they go to the Trash, in a folder named **MyEditor Settings**; if the Trash
can't take them (a Linux system without one, for example), they stay where they
are. On Windows they are deleted, as
Windows uninstallers do. When you remove MyEditor from **Settings > Apps** on
Windows, the uninstaller asks the same question at the end. An install for all
users of a Windows computer leaves everyone's settings alone.

> If you saved the private key of a Nostr account in MyEditor, it is part of
> these settings, so back it up first with **Back Up Account** in the
> **Nostr** menu. The question warns you when this applies.

When MyEditor can't remove itself (for example a Mac copy that was never moved
out of the disk image), it tells you the few steps to do it by hand, and
**Show Steps** opens the
[install guide](https://rinbal.github.io/my_editor/install/?remove=1) in remove
mode.

Removed MyEditor already, and want the settings gone too? They are in two
folders in your home folder, `.config/my_editor` and `.cache/my_editor`. On a
Mac or on Linux, this deletes them for good:
`rm -rf ~/.config/my_editor ~/.cache/my_editor`
