# Privacy and safety

MyEditor is a local app. Your notes are files on your computer, you need no account, and nothing about you or your writing is sent anywhere unless you publish it.

## Lock a note with a password

**File > Set Password…** locks the document with a password, as Pages does. It is encrypted in place, keeps its name and type, and asks for its password when it opens. Saving it again asks for nothing. **File > Change Password…** changes the password or removes it.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../images/password-dark.png">
  <img src="../images/password-light.png" alt="The Set Password alert for a note: a warning that a forgotten password cannot be recovered, and the password typed twice" width="300">
</picture>

- The file uses the open [age](https://age-encryption.org) format, so `age -d` opens it without MyEditor.
- A forgotten password cannot be recovered, by MyEditor or by anyone else. Keep it somewhere safe.
- A locked document is not saved as PDF or RTF, which cannot be locked, and is not knit with R Markdown, because R reads the file itself.

## Backups while you type

Files are saved when you choose **File > Save**. On top of that, what you type is backed up as you go: two seconds after you stop typing, and every fifteen seconds while you type. After a crash, MyEditor offers each backup back exactly as it was the next time it opens.

- Backups live in `~/.cache/my_editor/backups/`. A locked document's backups are encrypted too, and ask for its password when they are offered back.
- The status bar stays quiet while backups work. If one cannot be written, for example because the disk is full, it says "Couldn't keep a backup of this document." with **Try Again**.
- **File > Revert to Saved…** throws away the changes since the last save, after asking.

When MyEditor updates itself, every open tab comes back afterwards with its unsaved changes, so there is nothing to save first.

## What goes online

Without an account, MyEditor connects to the internet only for these:

- **Updates.** Once a day, when it starts or while it stays open, it asks GitHub whether a new version is out. An update is downloaded only when you choose to install it, and is checked against the fingerprint GitHub published for it.
- **Downloads you ask for.** The speech model for dictation on this computer, pandoc for Word documents, R and pandoc for R Markdown, and [LaTeX](latex.md#latex-itself) with the packages your documents need. Each comes from its official source, and nothing is downloaded until you agree.
- **Pictures on the web.** A picture in your document that lives at a web address is loaded from there, as in any browser.
- **Dictation on Windows.** Windows Voice Typing uses Microsoft's online service. Dictation on this computer (**Settings > Dictation**) works offline, and your voice never leaves the computer.

Spell checking uses your system's own checker. Links you click open in your browser.

## With an account

Publishing is optional, and nothing of it is active until you set up an account or look at a blog to import. Once you have an account, MyEditor talks to the relays and media servers of the Nostr network for the things you use: publishing, drafts, the Media Library and imports.

- Your text is private until you publish it.
- Drafts, with the pictures, sound and films in them, are encrypted with your own key before they leave the computer. Only you can open them. A media server sees that you store encrypted files, their size and when they are fetched, not what is in them.
- Pictures of a draft you open stay on this computer, as the pictures of your other documents do, in `~/.config/my_editor/blossom_cache/`. They are not encrypted there.
- With a key app, your private key never enters MyEditor. An account kept on this computer stores its key in a file only your user account can read.
- What you publish, or add to the Media Library, can be opened by anyone who has its link. MyEditor says so before it uploads.

[Publish what you write](nostr/README.md) explains each part.
