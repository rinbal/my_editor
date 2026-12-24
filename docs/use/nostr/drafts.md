# Drafts

A Nostr draft is a private copy of your work, kept on your relays and encrypted to your own key, so only you can read it. Open MyEditor on another computer with the same account, or another app that reads Nostr drafts, and your drafts are there. There is no cloud account and no separate service.

## Save and open drafts

- **Save a tab as a draft**: choose **File > Save As…** (**⇧⌘S** / **Ctrl+Shift+S**). While an account is in use, MyEditor asks **Where do you want to save?**: **Save to disk** or **Save as private Nostr draft**. **Remember this choice for this tab** skips the question next time.
- **Save again**: **⌘S** / **Ctrl+S** on a draft's tab saves the draft again, without a question, just like a file.
- **The Drafts panel**: **Nostr > Drafts** (**⇧⌘D** / **Ctrl+Shift+D**) shows your drafts beside the text, with a search field. Double-click a draft to open it in a tab. Right-click it for **Publish…**, **Copy Event ID** and **Delete Draft**.
- **Refresh**: **Nostr > Refresh Drafts** (**⌘R** / **F5**) reads the list again.

An article draft keeps the article's details too: its title, summary, cover, hashtags and the date it first went out. Publishing from a draft offers them all.

## Pictures, audio and video in a draft

They are as private as the text. When you save a draft, MyEditor encrypts each new picture, sound or film, the cover included, and puts the encrypted copy on your [media servers](media.md#media-servers). Only you can open it: the key is inside the draft, which is encrypted to you.

- **On another computer** with the same account, open the draft and its pictures appear. Sound and films load when you play them (up to 100 MB each). A small lock marks what only you can see.
- **When you publish**, MyEditor asks, then uploads the pictures for everyone. The published text holds only their public addresses.
- **Editing a published article**: its pictures are public already and stay as they are. New ones are private until you publish again.
- **Older drafts** whose pictures were uploaded for everyone stay as they are. MyEditor does not upload them again.
- **Without a connection**, nothing is half saved: MyEditor says what is missing, with **Try Again**, and your text stays in its tab. If it is a picture on its way to you, wait or try again before you save the draft as a file.
- **Your media servers don't take encrypted files?** A few don't. MyEditor then asks before it uploads anything that others could open. To keep it private, click **Cancel** and add another server in **Media Servers…**.
- **In another app**, or an older MyEditor, the text is all there, but the picture may not show. Publish such a draft from MyEditor: another app would publish an address nobody else can open.
- **When you delete a draft**, MyEditor also asks your media servers to delete its encrypted copies, unless another draft uses them. Copies of a picture you only took out of a draft, or have published since, stay on the servers, unreadable to anyone else. The Media Library lists them under **Encrypted Files**, where you can delete them.

## When your signer app is asleep

With a signer app, it is the signer that opens your drafts. While it does not answer (the phone is asleep, or the app is closed), the Drafts panel lists the drafts that are open and says the rest in one line, for example "48 drafts are locked until your signer app answers.", with **Try Again**. MyEditor asks again every minute, and when you come back to it; the drafts open as soon as your signer answers.

If you dismissed a request in your signer app by accident, the draft shows as failed. Double-click it, or choose **Retry Decryption**.

## Choose where drafts are kept

Drafts are saved on your usual relays. To keep them on relays of your own choosing, for example a relay you run yourself, choose **Nostr > Draft Relays…**, add up to ten relays, and click **Save**.

- MyEditor first copies every draft to the new relays and checks that it can read them back. Only then does the new choice take effect. If a draft cannot be copied, nothing changes and the sheet says what to do.
- The choice is kept on your relays, encrypted, so your other devices and apps that read it (Amethyst does) keep drafts in the same place.
- **Use My Usual Relays** goes back to your usual relays.
- If a relay you left stops answering, MyEditor keeps looking for drafts there in the background and moves them over once it answers. The sheet lists such relays under **Still looking for drafts on**; **Stop Looking…** gives one up.

## How long drafts stay

- Drafts you save never expire.
- A draft made by an import that you never change is removed after 90 days. Once you change and save it, it stays like any other draft.
- A draft saved by an earlier version of MyEditor keeps the end date it was saved with until you save it again. Its row says so: "Removed on … unless you save it again".
- Deleting a draft reaches your other devices too, so it does not come back.

[How MyEditor speaks Nostr](../../develop/nostr.md#drafts) has the technical details.
