# Drafts

A draft is a private text on all your devices. Only you can read it, and so are the pictures, sound and films in it. Open MyEditor on another computer with the same account, and your drafts are there.

## Save and open drafts

- **Save a new text**: **⌘S** / **Ctrl+S**. The first time, MyEditor asks **Where should the text live?**: **On this computer**, as a file, or **On all your devices**, as a draft in your account. Both are private.
- **Save again**: **⌘S** / **Ctrl+S** saves it in the same place, without a question. **File > Save As…** (**⇧⌘S** / **Ctrl+Shift+S**) asks again.
- **Closing and quitting wait**: a tab you close with **Save** stays until its draft is saved, then closes by itself. Quitting waits too and says so. If you choose **Quit Anyway**, your text is back the next time you open MyEditor.
- **The Drafts panel**: **Publish > Drafts** (**⇧⌘D** / **Ctrl+Shift+D**) shows your drafts beside the text, with a search field. Double-click a draft to open it in a tab. Right-click it for more, such as **Publish…** and **Delete Draft**.
- **What you wrote last comes first**: **Keep Writing** holds the drafts you changed in the last seven days, **Earlier** the older ones. Drafts an import made wait under **Imported** at the end, with their number. Click that line, or press **Return** on it, to open or close it. Once you change and save an imported draft, it moves up to your own.
- **Published is somewhere else**: once an article is public, it is listed in **Published** and not in Drafts any more, even while you change it. [What you published](publish.md#what-you-published)
- **Search** looks through all drafts, the closed **Imported** ones too.
- **Refresh**: **View > Refresh Drafts** (**⌘R** / **F5**) reads the list again.

Until you publish for the first time, a line over the list says who can read your drafts: "Private. Only you see these."

An article draft keeps the article's details too: its title, summary, cover, hashtags and the date it first went out. Publishing from a draft offers them all.

## Pictures, audio and video in a draft

They are as private as the text. When you save a draft, MyEditor encrypts each new picture, sound or film, the cover included, and puts the encrypted copy on your [media servers](media.md#media-servers). Only you can open it: the key is inside the draft, which is encrypted to you.

- **On another computer** with the same account, open the draft and its pictures appear. Sound and films load when you play them (up to 100 MB each). A small lock marks what only you can see.
- **When you publish**, MyEditor asks, then uploads the pictures for everyone. The published text holds only their public addresses.
- **Editing a published article**: its pictures are public already and stay as they are. New ones are private until you publish again.
- **Older drafts** whose pictures were uploaded for everyone stay as they are. MyEditor does not upload them again.
- **If a media server loses a copy**, saving the draft again on a computer that has the picture sends it again.
- **Without a connection**, nothing is half saved: MyEditor says what is missing, with **Try Again**, and your text stays in its tab. If it is a picture on its way to you, wait or try again before you save the draft as a file.
- **Your media servers don't take encrypted files?** A few don't. MyEditor then asks before it uploads anything that others could open. To keep it private, click **Cancel** and add another server in **Media Servers…**.
- **In another app**, or an older MyEditor, the text is all there, but the picture may not show. Publish such a draft from MyEditor: another app would publish an address nobody else can open.
- **When you delete a draft**, MyEditor also asks your media servers to delete its encrypted copies, unless another draft uses them or it can't be sure of that, for example while one of your relays does not answer. Copies of a picture you only took out of a draft, or have published since, stay on the servers, unreadable to anyone else. The Media Library lists them under **Encrypted Files**, where you can delete them.

## When your key app is asleep

With a key app, it is that app that opens your drafts. While it does not answer (the phone is asleep, or the app is closed), the Drafts panel lists the drafts that are open and says the rest in one line, for example "48 drafts are locked until your key app answers.", with **Try Again**. MyEditor asks again every minute, and when you come back to it; the drafts open as soon as it answers.

If you dismissed a request in your key app by accident, the draft shows as failed. Double-click it, or choose **Retry Decryption**.

## Choose where drafts are kept

Almost everyone can leave this alone: **Automatic** keeps drafts where your account already is. To keep them on relays of your own, for example one you run yourself, choose **Publish > Account > Where Drafts Are Kept…**, then **Only on relays I choose**, add up to ten, and click **Save**.

- MyEditor first copies every draft to the new relays and checks that it can read them back. Only then does the new choice take effect. If a draft cannot be copied, nothing changes and the sheet says what to do.
- The choice is kept on your relays, encrypted, so your other devices and apps that read it (Amethyst does) keep drafts in the same place.
- **Automatic** goes back to where they were before.
- If a relay you left stops answering, MyEditor keeps looking for drafts there in the background and moves them over once it answers. The sheet lists such relays under **Still looking for drafts on**; **Stop Looking…** gives one up.

## How long drafts stay

- Drafts you save never expire.
- A draft made by an import that you never change is removed after 90 days. Once you change and save it, it stays like any other draft.
- A draft saved by an earlier version of MyEditor keeps the end date it was saved with until you save it again. Its row says so: "Removed on … unless you save it again".
- Deleting a draft reaches your other devices too, so it does not come back.

[How MyEditor speaks Nostr](../../develop/nostr.md#drafts) has the technical details.
