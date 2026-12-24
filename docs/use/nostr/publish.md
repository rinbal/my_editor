# Publish

Write in MyEditor as always. When the text is ready, click **Publish** at the right end of the tab row, or choose it in the **Publish** menu. The first time, MyEditor asks for the name you want to publish under ([Your account](account.md)).

One sheet does the rest. At its head you choose what the text goes out as:

- **Article**: with a title, pictures and formatting. Reading apps show it like a page.
- **Short Post**: a few lines of plain text.

MyEditor has already chosen what fits your text; switch if you want the other one. Under the fields a globe says what happens: "After this, everyone can read it. It can't be taken back completely." Click **Publish**.

Then the lock beside the tabs turns into a globe, with **Copy Link** at hand. Later, click the globe to see since when the text is public, and under which name.

## A short post

**Publish > Publish as Short Post…** (**⌥⌘P** / **Ctrl+Shift+P**) opens the sheet on this page. Bold and italic are left out; list markers and link addresses stay. You can still change the text in the box; your document stays as it is. **People** under the box shows, by name, everyone who will hear about it.

A short post can't be changed once it is public. When it went out as you wrote it, its draft is removed, since the post is in **Published** now.

## An article

**Publish > Publish as Article…** (**⇧⌘A** / **Ctrl+Shift+A**) opens the sheet on this page, with a **Preview** card of how readers see it in their lists:

- **Title**: the article's own, else its first heading.
- **Summary**: one sentence, shown under the title in feeds.
- **Hashtags**: **Return** or a comma makes a tag, **×** or **Backspace** removes one.
- **Cover image**: **Choose…** from your [Media Library](media.md), drop a picture file on it, or **Remove** it. **Adjust…** frames it; 16:9 at 1600 × 900 pixels suits most readers.
- **People**: everyone the article tags, by name: people mentioned in the text, authors it quotes, and co-authors.
- **Show Details**: the article's **Web address**, the last part of its link. It is made from the title until you type one.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../../images/publish-dark.png">
  <img src="../../images/publish-light.png" alt="The publish sheet on Article: a preview card with a kite picture, then the title, summary, three hashtags and the cover image" width="720">
</picture>

The article's text is your document exactly as written: headings, bold, italic, links, lists, quotes, code, tables, footnotes and photo groups. Underline and colors have no Markdown and stay in your local file.

**Before it goes out, MyEditor checks the article.** Under the fields the sheet says what still keeps it from going out, such as a missing title or a cover address that can't be published, and **Publish** waits until that is fixed. **Show** takes you to the field. A secret key in the title, summary or text gets **Replace with Public Key** instead: the article then links to the key's owner. What would make the article better, such as a summary or a description for a picture, is one folded line of suggestions; they never stop you. For an article you handed in to a publication on [STANDUP](einundzwanzig.md), the check says **Ready for STANDUP** and also what helps an article on Discover. What only STANDUP refuses, such as an article longer than STANDUP takes, never keeps it from your relays: it is said as a suggestion. The same verdict is under the article's summary on the page (click it to open **Before Publishing** in Article Details), and in full in **Article Details**. **Publish both** checks the original too. STANDUP's editor checks with the same rules and words.

**Updating a published article.** When MyEditor recognizes an existing article, it asks before replacing it. **Replace Article** keeps the link and the original publication date. Relays may discard the previous version, so save a copy first if you need it.

**Moving to another device.** After publishing, save the text again, as a file or as a draft. MyEditor keeps with it who published it, its web address, when it first went out and which version is public. When you use the same account and web address on another device, you get the replacement warning even if the relays have no copy. Older files and drafts without this record still rely on local records and relay checks.

Anyone you share the Markdown file with can read this information in its `myeditor_publication` field. The draft keeps it inside the encrypted text. MyEditor leaves the field out of public articles. It contains no copy of the earlier text.

Changing the title of a saved draft or published article keeps its link. To publish a separate article, click **Choose New Web Address…** when offered, enter a different name and publish again. The earlier article stays at its original link. MyEditor checks the new link before publishing. **Cancel** returns to the sheet without publishing. If MyEditor can’t check the link, choose **Try Again** to avoid replacing an article by mistake.

## Article Details

**View > Article Details** (**⌥⌘I** / **Ctrl+F5**) opens the same details in a panel beside the document, as Pages has its inspector: first the check before publishing, then title, summary, cover, hashtags, authors, and under **Advanced** the web address and when it first went out. What you type there belongs to the article at once, and the publish sheet shows the same.

A Markdown file keeps these details in its front matter, the block at its top that Jekyll, Hugo and Obsidian use. MyEditor changes only the lines you changed, in the file's own style, and leaves everything else in that block as written.

## Write in another language

While an account is in use, choose the **Languages** icon beside **Preview**, or **Publish > Write in Another Language…**. Search for a language by name, including its native name, and choose it. A blank document opens immediately; choosing an existing version returns to its text. The recent choices are a shortcut to the full offline catalogue, including Thai, Lao, Khmer and Japanese.

The original stays beside your writing as a read-only reference. The reference icon hides it; in a narrow window the same action opens it and returns to your writing. **Article Details** uses that supplementary space. Selecting or copying reference text never changes what **Publish** sends. If a published reference changes, **Review** lets you compare it and deliberately use the new reference; unpublished original edits are not included automatically.

**Publish English**, for example, publishes only the English document. The review states when the original stays a private draft. The arrow attached to Publish offers **Publish both…**, shows both versions and names both in its final action. If one version already published, retry keeps that success and sends only unfinished work. Save linked documents as Markdown or as drafts to retain their private references; plain shared drafts do not carry private reference data between devices.

## Co-authors and zaps

**Add Co-Author…** names a person as a co-author. That is credit and nothing more. If you also want to share the zaps readers send, turn on **Share zaps equally with co-authors**: then everyone, you included, gets an equal share. A co-author without a Lightning address in their profile cannot receive zaps, and a line under the option says so. [Decision 4](../../decisions/0004-co-author-credit-zaps-optional.md) explains why.

## Mention people and quote posts

- **Mention**: type `@` at the start of a word, or choose **Insert > Mention…**. A list opens with the people you follow first; type a name to narrow it and choose one. "@Name" goes into the text as a link to the person, who hears about it. **Backspace** right after a mention removes it whole.
- **Quote a post or an article**: choose **Insert > Short Post or Article…** and paste its link (a `nostr:` link, or the address njump.me, Primal or YakiHonne shows it at). Readers show it as a card.
- **Audio and video**: **Insert > Audio or Video…**, or drop the file on the window. It shows as a card and goes to your media servers as a picture does; readers show a player. Nothing is published while an upload is still on its way.

## Pictures

Pictures you put into a document, and a cover you drop into Article Details, are private until you publish, then go to your media servers for everyone. Saved [as a draft](drafts.md#pictures-audio-and-video-in-a-draft), they go there encrypted, for you alone. **Settings > Upload files: Right Away** uploads them as soon as you add them instead. Camera and location details are removed from a cover before it is uploaded.

## Send a text to an editorial team

Publications on [EINUNDZWANZIG STANDUP](https://media.einundzwanzig.space) have an editorial team that reads what writers hand in. You don't need to be a member: a publication that takes guest posts takes them from anyone.

- **Publish > Send to an Editorial Team…** hands in the text in front: title, summary and cover as for an article, then the publication. The sheet says who publishes the text: you, or the publication under your name.
- **Publish > Submitted** (**⇧⌘Y** / **Ctrl+Shift+Y**) lists what you handed in, with each one's state and your conversation with the team. From there you can **Hand In New Version…**, **Withdraw…**, **Take the Correction** or **Ask a Question**.
- When the team accepts the text, **Confirm Share…** shows how the zaps are shared, and you confirm. A Lightning address in your profile lets your share reach you; you can add it later too.

Only you and the team can read the text and the conversation. The server sees titles and states, never the text.

## What you published

Choose **Publish > Published** (**⇧⌘B** / **Ctrl+Shift+B**) to see what is public, in the same panel as your drafts:

- **You Changed Something** comes first: articles you changed and saved since. Readers still see the version before, until you publish again.
- Then your articles by month, newest first. Two or more short posts of a month share one line, **Short Posts**, with their number; click it, or press **Return** on it, to open or close it. Search looks through the closed ones too. **Load More Posts** at the end brings older ones.

Every text is listed once: an article that is public is here, and not in Drafts. **View > Refresh Published** (**⌘R** / **F5**) reads the list again. Right-click a row, or press the Menu key, for:

- **Edit Article**: opens it in a tab, with your changes if there are any. Publishing it again replaces it and keeps its address and first date. **Edit the Public Version** opens what readers see instead.
- **Copy Link**: copies its web address, to share.
- **Open in Standup Discover** (**Open in njump** for a short post), or in the reader you chose under **Settings > Open posts on the web in**: shows it on the web. **Open With** offers the other readers, such as njump, YakiHonne, Primal and noStrudel.
- **Delete…** asks first, then requests removal from the relays. For an article, the request normally covers the selected version and all versions at the same address up to the time of the request. Relays may retain copies, as may people and apps that saved the article.

## If something goes wrong

When no relay takes a post, the sheet says so in one sentence and offers **Try Again**; nothing is lost. When only some relays answer, MyEditor carries on quietly: one relay is enough for readers to find your post.
