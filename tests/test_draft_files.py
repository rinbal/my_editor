# SPDX-FileCopyrightText: 2026 rinbal
# SPDX-License-Identifier: AGPL-3.0-or-later
"""How a private draft's encrypted text names its files (nostr/draft_files.py):
written and read back exactly, and never in anything a reader or another
person's app is given."""

import hashlib
import json
import re

from nostr.draft_files import (
    DRAFT_FILES, DraftFile, by_content, copies_only_of, file_shown, for_showing, private_names_in,
    take_in, without_shown, write_out,
)
from nostr.drafts import (
    build_inner_event, derive_preview_snippet, parse_inner_event, serialize_inner_event,
)
from nostr.refs import PRIVATE_FILE_REFUSED, signing_refusal
from picture_names import asset_key

SHA = hashlib.sha256(b"the picture").hexdigest()
CIPHER = hashlib.sha256(b"its encrypted copy").hexdigest()
FILE = DraftFile(sha256=SHA, cipher_sha256=CIPHER, key=bytes(range(32)), mime="image/png",
                 size=11, servers=("https://one.example", "https://two.example"),
                 name="Am_See (1) – früh.png")
KEY = asset_key(SHA)


def test_a_drafts_files_survive_being_encrypted_and_read_again():
    text = f"![Der See]({KEY}#wide)\n\nWords [a link](https://x.example/{SHA}.png) {KEY} end"
    wire = write_out(text, {SHA: FILE})
    assert KEY not in wire and f"https://one.example/{CIPHER}#enc=smf1&" in wire
    assert wire.count("#wide)") == 1, "how a picture is laid out stays at the end"
    assert take_in(wire) == (text, {SHA: FILE})


def test_another_apps_way_of_writing_the_address_still_opens():
    wire = write_out(f"![x]({KEY})", {SHA: FILE})
    assert take_in(wire.replace("&", "&amp;")) == (f"![x]({KEY})", {SHA: FILE})


def test_an_address_holds_nothing_markdown_or_a_hash_search_would_take_apart():
    opens = FILE.address.split("#", 1)[1]
    assert not re.search(r"[\s()<>\[\]*_~`\\\"']", opens)
    assert not re.search(r"[0-9a-f]{64}", opens), "only the encrypted file is named by a hash"


def test_an_address_that_names_nothing_safe_is_left_as_it_is():
    for wrong in (FILE.address.replace("https://one", "http://one"),
                  FILE.address.replace("key=", "key=1"), FILE.address.replace("enc=smf1", "enc=x")):
        assert take_in(wrong) == (wrong, {})


def test_a_drafts_event_carries_its_files_in_the_encrypted_text_only():
    inner = build_inner_event(kind=30023, content=f"Hello\n\n![x]({KEY})", pubkey_hex="a" * 64,
                              tags=[["title", "T"], ["image", KEY]], created_at=1)
    inner[DRAFT_FILES] = {SHA: FILE}
    payload = json.loads(serialize_inner_event(inner))
    assert set(payload) == {"kind", "content", "tags", "created_at", "pubkey"}
    assert payload["tags"][1] == ["image", FILE.address]

    back = parse_inner_event(json.dumps(payload))
    assert back["content"] == inner["content"] and back["tags"] == inner["tags"]
    assert back[DRAFT_FILES] == {SHA: FILE}
    assert derive_preview_snippet(f"{KEY}\n\nThe words") == "The words"
    assert "key" not in repr(FILE)


def test_no_event_that_names_a_private_file_is_signed():
    for text in (FILE.address, FILE.address.replace("&", "&amp;"), KEY):
        assert private_names_in(text)
        assert signing_refusal({"kind": 1, "content": f"See {text}", "tags": []}) \
            == PRIVATE_FILE_REFUSED
        assert signing_refusal({"kind": 30023, "content": "", "tags": [["image", text]]}) \
            == PRIVATE_FILE_REFUSED
    assert signing_refusal({"kind": 1, "content": f"https://one.example/{SHA}.png",
                            "tags": []}) is None


def test_a_preview_is_told_an_address_that_leads_nowhere():
    shown = for_showing(f"![x]({KEY})", lambda _sha: "video/mp4")
    address = shown[5:-1]
    assert address.endswith(".mp4") and ".invalid/" in address
    assert file_shown(address) == SHA and file_shown(f"https://x.example/{SHA}.mp4") == ""
    # Among words a film has no player: it is called by its name.
    among = for_showing(f"{KEY}\n\n- See {KEY}", lambda _sha: "video/mp4", lambda _sha: "Our_sea.mp4")
    assert among == f"{address}\n\n- See [Our\\_sea.mp4]({address})"
    assert for_showing(f"See {KEY}", lambda _sha: "video/mp4", plain=True) == "See video"
    assert without_shown(f'<p>Hi <img src="{address}" /></p>') == "<p>Hi </p>"


def test_a_published_text_compares_as_the_draft_it_came_from():
    draft = f"![x]({KEY}#wide) and {KEY}"
    published = f"![x](https://cdn.example/{SHA}.png#wide) and https://cdn.example/{SHA}.png"
    assert by_content(published) == by_content(draft)
    assert by_content(f"https://cdn.example/{CIPHER}.png") != by_content(KEY)


def test_only_copies_no_kept_draft_names_go_with_a_deleted_one():
    other = DraftFile(sha256="1" * 64, cipher_sha256="2" * 64, key=bytes(32), mime="image/png",
                      size=1, servers=("https://one.example",))
    assert copies_only_of([FILE, other, other], [FILE]) == [("2" * 64, "https://one.example")]
