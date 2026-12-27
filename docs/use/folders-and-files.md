# Folders and files

MyEditor shows the folders of your computer the way the Finder and Explorer do: the sidebar on the left, the files of the folder you choose beside it, and the file you open on the right. The disk is the truth. There is no library of MyEditor's own, no database and no hidden copy: what you move, rename or delete here happens to the real file, and what you change in the Finder or Explorer shows here at once.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../images/folders-dark.png">
  <img src="../images/folders-light.png" alt="The sidebar with a trip folder, its notes, PDF and spreadsheet in the file list, and the selected note open on the right" width="720">
</picture>

## Folders, files, or only the document

The control with three small pictures at the top left of the window chooses what stands beside your document. Each picture shows the window it gives:

- **Folders, Files and Document**: the sidebar, the file list and the document.
- **Files and Document**: the file list and the document. The folder's name above the list is then a menu, so you can still go to another folder.
- **Document Only**: nothing beside the document.

The control is always the first thing at the top left, whichever column that is. (With nothing beside the document that is the start of the toolbar; with the toolbar hidden by **View > Show Toolbar**, or in a very narrow window, the start of the tab row.) **View > Show Sidebar** (**⌃⌘S** on a Mac) and **View > Show File List** (**⌃⌘L**) step between the same three: showing the sidebar shows the list with it, and hiding the list hides the sidebar too.

## The sidebar

Choose **File > Add Folder to Sidebar…** (**⌃⌘T** on a Mac), or **Add Folder…** in the sidebar, to add a folder of your computer: your notes, a project, a shared drive. Add as many as you like. (Blogs you [bring along](nostr/imports.md#your-websites) are listed below them, under **Websites**.) The sidebar has two parts:

- **Recents** (the files changed most lately) and **All Files** gather files from every folder you added.
- **On My Mac** (**This PC** on Windows, **On This Computer** on Linux) lists each folder you added, with its subfolders under it. They are the same folders you see in the Finder or Explorer.

Right-click a folder for **New Note**, **New Folder**, **Add Files…**, **Show in Finder** (**Show in Explorer**, **Show in File Manager**), **Copy Path**, **Rename…** and **Move to Trash**. **Remove from Sidebar** only forgets a folder here; nothing on the disk changes.

## The file list

The list beside the sidebar shows the files of what you chose there, newest first, grouped by day (**Today**, **Yesterday**, **Previous 7 Days** and so on). Each row says a little about its file:

- a **note** shows its first line, how many words it has and how many pictures;
- a **picture** shows its size in pixels and on the disk, any other file its size on the disk;
- **Open** marks a file that is open in a tab.

Above the list:

- **View** (the button with the lines): **as List** or **as Gallery**, and **Sort by Date Modified** or **Sort by Name**.
- **New Note** (the pencil) makes a note in the folder shown.
- **Search** finds files by name, and notes by their first line.
- **All, Notes, Media, Documents**: the switch under the search field shows one kind only.

Select a file and press **Space** for **Quick Look**: a panel over the window. The arrow keys move through the list and the panel follows. **Space** or **Escape** closes it.

### Info

**Info** under the list says where the selected file really is and what it holds: **Where** (the folders that lead to it, from your home folder, under the names the Finder shows), when it was **Modified** and **Created**, and for a note its **Length**, what it **Contains** (pictures and links) and its **Tags**. Click a folder in **Where** to go there, or **Show in Finder** (**Show in Explorer**, **Show in File Manager**) to see the file in its place on the disk. Click **Info** to fold it away.

## Move, rename and delete

- Drag files onto a folder in the sidebar to move them, or use **Move to…** in the right-click menu.
- Files dragged in from the Finder or Explorer are copied into the folder you drop them on. Files dragged out to the Finder, Mail or Messages are the real files.
- **Rename…** asks before it changes a file's extension, as the Finder does.
- **Move to Trash** (**⌘⌫** / **Delete**) asks first, then puts the files in the Trash (the Recycle Bin on Windows), where you can get them back.

**Links keep working.** When you rename or move a file, every note in your sidebar folders that links to it is updated, and a note's pictures folder (`<name>_media`) moves and is renamed with its note. The status bar says how many notes were updated. A note that is open with unsaved changes is left alone, and the status bar names it, so nothing you typed is overwritten.

## Every kind of file

Click a file to open it in a tab. Notes and text open in the editor, PDFs in the [PDF reader](pdf.md), spreadsheets as [tables you can edit](spreadsheets.md). Everything else gets a viewer:

- **Pictures** fit the window, with **Fit**, **Zoom In** and **Zoom Out**.
- **Films and sound** play in a player of their own.
- **Word and Writer documents** (`.docx`, `.odt`) open in a reading view with their text, tables and pictures, without the exact page layout. With pandoc the view is closer to the original; **Install pandoc…** installs it from its official source.
- **Numbers, Pages, Keynote, PowerPoint and older Office files** show the preview picture their app saved in the file.
- **Any other file** shows a card with its kind, size and the date it changed.

The bar above a viewer offers only what makes sense for the file:

- **Open in Numbers** (or Excel, LibreOffice, Preview: always the app your computer uses for that file). The arrow beside it is **Open With**, with the other apps that can open it. When no app is set, the button says **Open With…**.
- **Show in Finder** (**Show in Explorer**, **Show in File Manager**).
- **Insert into Note**, for pictures, films and sound: puts the file into the note you are writing. A file in the same sidebar folder as the note is linked where it is, without a copy.
- **Import as Note**, for `.docx` and `.odt`: makes a Markdown note of the document beside it, with its pictures in the note's own folder. The document stays as it is.

The file list's right-click menu has the same commands. When an office file is open in another app, the viewer says so and shows the last saved version.


## Open documents

Every open file has a tab in the row above it. The tabs share the row: each is as wide as the others, and they get narrower as you open more, down to a name you can still read. A note shows its name without `.md`.

- **Close** a tab with the × on it, which shows on the tab in front and under the pointer. Hold **Option** (**Alt**) while you click it to close all the other tabs. A dot in its place says the document has changes that are not saved.
- **Many documents.** The ones that no longer fit wait in a list. The button at the end of the row says how many, and opens the list: the document in front first, then the others by when you last used them. Type to find one by its name, and press **Return** to bring it forward. **View > Show All Tabs** (**⌃⌘A** / **Alt+0**) opens the same list.
- **Keys.** Besides [the keys for tabs](shortcuts.md), the arrow keys, **Home**, **End** and **Delete** work while the row has the focus.
- **Drag** a tab to another place in the row.

## Room for the text

The sidebar, the file list and the other panels open beside the text, never over it: the window grows to make room, so the text keeps its place and its width. Closing a panel gives the room back. When the screen is full, the text gives way, but never below a readable line; if even that does not fit, the sidebar folds away first, and choosing a folder in it brings the file list back in its place.

Drag the thin line between a panel and the text to make the panel wider or narrower. MyEditor remembers each width.
