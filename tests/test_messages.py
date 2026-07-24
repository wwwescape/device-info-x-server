import uuid
from datetime import datetime

import pytest

from tests.conftest import auth_headers


def _ts(value: str) -> datetime:
    return datetime.fromisoformat(value)


async def test_messaging_requires_pairing(client, alice):
    r = await client.get("/api/v1/messages", headers=auth_headers(alice))
    assert r.status_code == 409


async def test_send_and_list_message(client, paired):
    alice, bob = paired
    r = await client.post(
        "/api/v1/messages",
        json={"type": "text", "body": "hey", "client_message_id": str(uuid.uuid4())},
        headers=auth_headers(alice),
    )
    assert r.status_code == 201
    message = r.json()
    assert message["body"] == "hey"
    assert message["sender_id"] == alice["id"]

    r = await client.get("/api/v1/messages", headers=auth_headers(bob))
    assert r.status_code == 200
    items = r.json()
    assert len(items) == 1
    assert items[0]["id"] == message["id"]


async def test_send_is_idempotent_on_client_message_id(client, paired):
    alice, _bob = paired
    client_message_id = str(uuid.uuid4())
    payload = {"type": "text", "body": "once", "client_message_id": client_message_id}

    r1 = await client.post("/api/v1/messages", json=payload, headers=auth_headers(alice))
    r2 = await client.post("/api/v1/messages", json=payload, headers=auth_headers(alice))
    assert r1.status_code == 201
    assert r2.status_code == 201
    assert r1.json()["id"] == r2.json()["id"]

    r = await client.get("/api/v1/messages", headers=auth_headers(alice))
    assert len(r.json()) == 1


async def test_only_sender_can_edit(client, paired):
    alice, bob = paired
    r = await client.post(
        "/api/v1/messages",
        json={"type": "text", "body": "typo", "client_message_id": str(uuid.uuid4())},
        headers=auth_headers(alice),
    )
    message_id = r.json()["id"]

    r = await client.patch(
        f"/api/v1/messages/{message_id}", json={"body": "not a typo"}, headers=auth_headers(bob)
    )
    assert r.status_code == 403

    r = await client.patch(
        f"/api/v1/messages/{message_id}", json={"body": "not a typo"}, headers=auth_headers(alice)
    )
    assert r.status_code == 200
    assert r.json()["body"] == "not a typo"
    assert r.json()["edited_at"] is not None


async def test_delete_flags_and_scrubs_for_partner_only(client, paired):
    alice, bob = paired
    r = await client.post(
        "/api/v1/messages",
        json={"type": "text", "body": "secret", "client_message_id": str(uuid.uuid4())},
        headers=auth_headers(alice),
    )
    message_id = r.json()["id"]
    sent_updated_at = r.json()["updated_at"]

    r = await client.delete(f"/api/v1/messages/{message_id}", headers=auth_headers(bob))
    assert r.status_code == 403

    r = await client.delete(f"/api/v1/messages/{message_id}", headers=auth_headers(alice))
    assert r.status_code == 200
    deleted = r.json()
    assert deleted["deleted_at"] is not None
    assert deleted["body"] == "secret"  # the sender keeps their own content, so they can undo
    assert _ts(deleted["updated_at"]) > _ts(sent_updated_at)

    # still listed (as a tombstone) for both â€” scrubbed for the partner only
    r = await client.get("/api/v1/messages", headers=auth_headers(alice))
    assert [m["body"] for m in r.json()] == ["secret"]
    r = await client.get("/api/v1/messages", headers=auth_headers(bob))
    items = r.json()
    assert len(items) == 1
    assert items[0]["deleted_at"] is not None
    assert items[0]["body"] is None

    # no further operations on a deleted message
    r = await client.post(f"/api/v1/messages/{message_id}/pin", headers=auth_headers(bob))
    assert r.status_code == 404
    r = await client.delete(f"/api/v1/messages/{message_id}", headers=auth_headers(alice))
    assert r.status_code == 404


async def test_restore_brings_message_back_for_both(client, paired):
    alice, bob = paired
    r = await client.post(
        "/api/v1/messages",
        json={"type": "text", "body": "oops", "client_message_id": str(uuid.uuid4())},
        headers=auth_headers(alice),
    )
    message_id = r.json()["id"]

    # not deleted yet
    r = await client.post(f"/api/v1/messages/{message_id}/restore", headers=auth_headers(alice))
    assert r.status_code == 404

    deleted_at = (await client.delete(f"/api/v1/messages/{message_id}", headers=auth_headers(alice))).json()

    r = await client.post(f"/api/v1/messages/{message_id}/restore", headers=auth_headers(bob))
    assert r.status_code == 403

    r = await client.post(f"/api/v1/messages/{message_id}/restore", headers=auth_headers(alice))
    assert r.status_code == 200
    assert r.json()["deleted_at"] is None
    assert _ts(r.json()["updated_at"]) > _ts(deleted_at["updated_at"])

    r = await client.get("/api/v1/messages", headers=auth_headers(bob))
    assert r.json()[0]["body"] == "oops"
    assert r.json()[0]["deleted_at"] is None


async def test_changed_after_returns_deletes_of_older_messages(client, paired):
    alice, bob = paired
    r = await client.post(
        "/api/v1/messages",
        json={"type": "text", "body": "first", "client_message_id": str(uuid.uuid4())},
        headers=auth_headers(alice),
    )
    first = r.json()
    await client.post(
        "/api/v1/messages",
        json={"type": "text", "body": "second", "client_message_id": str(uuid.uuid4())},
        headers=auth_headers(alice),
    )
    r = await client.get("/api/v1/messages", headers=auth_headers(bob))
    watermark = max(r.json(), key=lambda m: _ts(m["updated_at"]))["updated_at"]

    await client.delete(f"/api/v1/messages/{first['id']}", headers=auth_headers(alice))

    r = await client.get("/api/v1/messages", params={"changed_after": watermark}, headers=auth_headers(bob))
    assert r.status_code == 200
    items = r.json()
    assert [m["id"] for m in items] == [first["id"]]
    assert items[0]["deleted_at"] is not None
    assert items[0]["body"] is None


async def test_bulk_delete_wipes_entire_conversation_for_both_partners(client, paired):
    alice, bob = paired
    for sender, body in ((alice, "alice's"), (bob, "bob's")):
        r = await client.post(
            "/api/v1/messages",
            json={"type": "text", "body": body, "client_message_id": str(uuid.uuid4())},
            headers=auth_headers(sender),
        )
        assert r.status_code == 201

    # either partner can trigger the wipe â€” not scoped to who sent what
    r = await client.delete("/api/v1/messages", headers=auth_headers(alice))
    assert r.status_code == 204

    r = await client.get("/api/v1/messages", headers=auth_headers(bob))
    assert r.json() == []

    # idempotent â€” nothing left to delete a second time
    r = await client.delete("/api/v1/messages", headers=auth_headers(bob))
    assert r.status_code == 204


async def test_pin_is_visible_to_both_partners(client, paired):
    alice, bob = paired
    r = await client.post(
        "/api/v1/messages",
        json={"type": "text", "body": "important", "client_message_id": str(uuid.uuid4())},
        headers=auth_headers(alice),
    )
    message_id = r.json()["id"]

    r = await client.post(f"/api/v1/messages/{message_id}/pin", headers=auth_headers(bob))
    assert r.status_code == 200
    assert r.json()["is_pinned"] is True

    r = await client.get("/api/v1/messages/pinned", headers=auth_headers(alice))
    assert len(r.json()) == 1


async def test_star_is_private_per_user(client, paired):
    alice, bob = paired
    r = await client.post(
        "/api/v1/messages",
        json={"type": "text", "body": "starred by alice", "client_message_id": str(uuid.uuid4())},
        headers=auth_headers(alice),
    )
    message_id = r.json()["id"]

    r = await client.post(f"/api/v1/messages/{message_id}/star", headers=auth_headers(alice))
    assert r.status_code == 204

    r = await client.get("/api/v1/messages/starred", headers=auth_headers(alice))
    assert len(r.json()) == 1

    r = await client.get("/api/v1/messages/starred", headers=auth_headers(bob))
    assert r.json() == []


async def test_reaction_add_and_remove(client, paired):
    alice, bob = paired
    r = await client.post(
        "/api/v1/messages",
        json={"type": "text", "body": "funny", "client_message_id": str(uuid.uuid4())},
        headers=auth_headers(alice),
    )
    message_id = r.json()["id"]

    r = await client.post(
        f"/api/v1/messages/{message_id}/reactions", json={"emoji": "ðŸ˜‚"}, headers=auth_headers(bob)
    )
    assert r.status_code == 200
    assert r.json()["reactions"] == [{"user_id": bob["id"], "emoji": "ðŸ˜‚"}]

    r = await client.delete(f"/api/v1/messages/{message_id}/reactions", headers=auth_headers(bob))
    assert r.status_code == 204


async def test_mark_read_only_by_non_sender(client, paired):
    alice, bob = paired
    r = await client.post(
        "/api/v1/messages",
        json={"type": "text", "body": "read me", "client_message_id": str(uuid.uuid4())},
        headers=auth_headers(alice),
    )
    message_id = r.json()["id"]
    assert r.json()["read_at"] is None

    r = await client.post(f"/api/v1/messages/{message_id}/read", headers=auth_headers(bob))
    assert r.status_code == 200
    assert r.json()["read_at"] is not None


async def test_mark_delivered_only_by_non_sender(client, paired):
    alice, bob = paired
    r = await client.post(
        "/api/v1/messages",
        json={"type": "text", "body": "deliver me", "client_message_id": str(uuid.uuid4())},
        headers=auth_headers(alice),
    )
    message_id = r.json()["id"]
    assert r.json()["delivered_at"] is None

    r = await client.post(f"/api/v1/messages/{message_id}/delivered", headers=auth_headers(bob))
    assert r.status_code == 200
    assert r.json()["delivered_at"] is not None
    assert r.json()["read_at"] is None


async def test_mark_read_backfills_delivered_at(client, paired):
    alice, bob = paired
    r = await client.post(
        "/api/v1/messages",
        json={"type": "text", "body": "skip straight to read", "client_message_id": str(uuid.uuid4())},
        headers=auth_headers(alice),
    )
    message_id = r.json()["id"]

    r = await client.post(f"/api/v1/messages/{message_id}/read", headers=auth_headers(bob))
    assert r.status_code == 200
    assert r.json()["read_at"] is not None
    assert r.json()["delivered_at"] is not None


async def test_video_message_requires_media_of_right_category(client, paired):
    alice, _bob = paired
    r = await client.post(
        "/api/v1/messages",
        json={"type": "video", "client_message_id": str(uuid.uuid4())},
        headers=auth_headers(alice),
    )
    assert r.status_code == 422

    r = await client.post(
        "/api/v1/media",
        files={"file": ("clip.mp4", b"fake video bytes", "video/mp4")},
        data={"category": "message_video"},
        headers=auth_headers(alice),
    )
    assert r.status_code == 201, r.text
    media_id = r.json()["id"]

    r = await client.post(
        "/api/v1/messages",
        json={"type": "video", "media_id": media_id, "client_message_id": str(uuid.uuid4())},
        headers=auth_headers(alice),
    )
    assert r.status_code == 201, r.text
    assert r.json()["type"] == "video"
    assert r.json()["media_id"] == media_id


async def test_media_group_id_round_trips_across_sibling_messages(client, paired):
    alice, bob = paired
    group_id = str(uuid.uuid4())
    sent_ids = []
    for filename in ("one.jpg", "two.jpg"):
        r = await client.post(
            "/api/v1/media",
            files={"file": (filename, b"fake image bytes", "image/jpeg")},
            data={"category": "message_image"},
            headers=auth_headers(alice),
        )
        assert r.status_code == 201, r.text
        media_id = r.json()["id"]

        r = await client.post(
            "/api/v1/messages",
            json={
                "type": "image",
                "media_id": media_id,
                "client_message_id": str(uuid.uuid4()),
                "media_group_id": group_id,
            },
            headers=auth_headers(alice),
        )
        assert r.status_code == 201, r.text
        assert r.json()["media_group_id"] == group_id
        sent_ids.append(r.json()["id"])

    r = await client.get("/api/v1/messages", headers=auth_headers(bob))
    assert r.status_code == 200
    by_id = {m["id"]: m for m in r.json()}
    assert by_id[sent_ids[0]]["media_group_id"] == group_id
    assert by_id[sent_ids[1]]["media_group_id"] == group_id

    # a message sent without one still comes back null, not an accidental default
    r = await client.post(
        "/api/v1/messages",
        json={"type": "text", "body": "not in an album", "client_message_id": str(uuid.uuid4())},
        headers=auth_headers(alice),
    )
    assert r.status_code == 201
    assert r.json()["media_group_id"] is None


async def test_search_finds_matching_body(client, paired):
    alice, _bob = paired
    await client.post(
        "/api/v1/messages",
        json={"type": "text", "body": "let's get pizza tonight", "client_message_id": str(uuid.uuid4())},
        headers=auth_headers(alice),
    )
    await client.post(
        "/api/v1/messages",
        json={"type": "text", "body": "completely unrelated", "client_message_id": str(uuid.uuid4())},
        headers=auth_headers(alice),
    )

    r = await client.get("/api/v1/messages/search", params={"q": "pizza"}, headers=auth_headers(alice))
    assert r.status_code == 200
    results = r.json()
    assert len(results) == 1
    assert "pizza" in results[0]["body"]


# --- Polls -------------------------------------------------------------------------


def _poll_payload(question: str = "Pizza or sushi?", options: list[str] | None = None, allows_multiple: bool = False):
    return {
        "type": "poll",
        "body": question,
        "client_message_id": str(uuid.uuid4()),
        "poll": {
            "options": [{"text": text} for text in (options or ["Pizza", "Sushi"])],
            "allows_multiple": allows_multiple,
        },
    }


async def test_send_poll_creates_options_with_zero_votes(client, paired):
    alice, _bob = paired
    r = await client.post("/api/v1/messages", json=_poll_payload(), headers=auth_headers(alice))
    assert r.status_code == 201, r.text
    message = r.json()
    assert message["type"] == "poll"
    assert message["body"] == "Pizza or sushi?"
    poll = message["poll"]
    assert poll["allows_multiple"] is False
    assert poll["closed_at"] is None
    assert [option["text"] for option in poll["options"]] == ["Pizza", "Sushi"]
    assert all(option["vote_count"] == 0 and option["voted_by"] == [] for option in poll["options"])


async def test_send_poll_allows_multiple_persisted(client, paired):
    alice, _bob = paired
    r = await client.post(
        "/api/v1/messages", json=_poll_payload(allows_multiple=True), headers=auth_headers(alice)
    )
    assert r.status_code == 201, r.text
    assert r.json()["poll"]["allows_multiple"] is True


async def test_send_poll_requires_a_question(client, paired):
    alice, _bob = paired
    payload = _poll_payload()
    payload["body"] = None
    r = await client.post("/api/v1/messages", json=payload, headers=auth_headers(alice))
    assert r.status_code == 422


async def test_send_poll_rejects_too_few_options(client, paired):
    alice, _bob = paired
    r = await client.post(
        "/api/v1/messages", json=_poll_payload(options=["Only one"]), headers=auth_headers(alice)
    )
    assert r.status_code == 422


async def test_send_poll_rejects_too_many_options(client, paired):
    alice, _bob = paired
    r = await client.post(
        "/api/v1/messages",
        json=_poll_payload(options=[f"Option {i}" for i in range(13)]),
        headers=auth_headers(alice),
    )
    assert r.status_code == 422


async def test_non_poll_message_type_ignores_missing_poll_field(client, paired):
    alice, _bob = paired
    r = await client.post(
        "/api/v1/messages",
        json={"type": "text", "body": "just text", "client_message_id": str(uuid.uuid4())},
        headers=auth_headers(alice),
    )
    assert r.status_code == 201, r.text
    assert r.json()["poll"] is None


async def test_vote_single_select_moves_vote_between_options(client, paired):
    alice, bob = paired
    r = await client.post("/api/v1/messages", json=_poll_payload(), headers=auth_headers(alice))
    message_id = r.json()["id"]
    pizza_id, sushi_id = (option["id"] for option in r.json()["poll"]["options"])

    r = await client.put(
        f"/api/v1/messages/{message_id}/poll/vote",
        json={"option_ids": [pizza_id]},
        headers=auth_headers(bob),
    )
    assert r.status_code == 200, r.text
    options_by_id = {option["id"]: option for option in r.json()["poll"]["options"]}
    assert options_by_id[pizza_id]["vote_count"] == 1
    assert options_by_id[pizza_id]["voted_by"] == [bob["id"]]
    assert options_by_id[sushi_id]["vote_count"] == 0

    # moving the vote to a different option replaces the prior selection, doesn't add to it
    r = await client.put(
        f"/api/v1/messages/{message_id}/poll/vote",
        json={"option_ids": [sushi_id]},
        headers=auth_headers(bob),
    )
    assert r.status_code == 200, r.text
    options_by_id = {option["id"]: option for option in r.json()["poll"]["options"]}
    assert options_by_id[pizza_id]["vote_count"] == 0
    assert options_by_id[sushi_id]["vote_count"] == 1


async def test_vote_empty_list_retracts_vote(client, paired):
    alice, bob = paired
    r = await client.post("/api/v1/messages", json=_poll_payload(), headers=auth_headers(alice))
    message_id = r.json()["id"]
    pizza_id = r.json()["poll"]["options"][0]["id"]

    r = await client.put(
        f"/api/v1/messages/{message_id}/poll/vote",
        json={"option_ids": [pizza_id]},
        headers=auth_headers(bob),
    )
    assert r.json()["poll"]["options"][0]["vote_count"] == 1

    r = await client.put(
        f"/api/v1/messages/{message_id}/poll/vote", json={"option_ids": []}, headers=auth_headers(bob)
    )
    assert r.status_code == 200, r.text
    assert r.json()["poll"]["options"][0]["vote_count"] == 0


async def test_vote_multi_select_allows_both_options_and_replaces_selection(client, paired):
    alice, bob = paired
    r = await client.post(
        "/api/v1/messages", json=_poll_payload(allows_multiple=True), headers=auth_headers(alice)
    )
    message_id = r.json()["id"]
    pizza_id, sushi_id = (option["id"] for option in r.json()["poll"]["options"])

    r = await client.put(
        f"/api/v1/messages/{message_id}/poll/vote",
        json={"option_ids": [pizza_id, sushi_id]},
        headers=auth_headers(bob),
    )
    assert r.status_code == 200, r.text
    options_by_id = {option["id"]: option for option in r.json()["poll"]["options"]}
    assert options_by_id[pizza_id]["vote_count"] == 1
    assert options_by_id[sushi_id]["vote_count"] == 1

    # sending a smaller selection replaces the whole thing, not an incremental toggle
    r = await client.put(
        f"/api/v1/messages/{message_id}/poll/vote",
        json={"option_ids": [pizza_id]},
        headers=auth_headers(bob),
    )
    assert r.status_code == 200, r.text
    options_by_id = {option["id"]: option for option in r.json()["poll"]["options"]}
    assert options_by_id[pizza_id]["vote_count"] == 1
    assert options_by_id[sushi_id]["vote_count"] == 0


async def test_vote_rejects_option_id_from_a_different_poll(client, paired):
    alice, bob = paired
    r1 = await client.post("/api/v1/messages", json=_poll_payload(), headers=auth_headers(alice))
    message_id = r1.json()["id"]

    r2 = await client.post(
        "/api/v1/messages",
        json=_poll_payload(question="Cats or dogs?", options=["Cats", "Dogs"]),
        headers=auth_headers(alice),
    )
    other_poll_option_id = r2.json()["poll"]["options"][0]["id"]

    r = await client.put(
        f"/api/v1/messages/{message_id}/poll/vote",
        json={"option_ids": [other_poll_option_id]},
        headers=auth_headers(bob),
    )
    assert r.status_code == 422


async def test_vote_rejects_multiple_selections_on_single_select_poll(client, paired):
    alice, bob = paired
    r = await client.post("/api/v1/messages", json=_poll_payload(), headers=auth_headers(alice))
    message_id = r.json()["id"]
    option_ids = [option["id"] for option in r.json()["poll"]["options"]]

    r = await client.put(
        f"/api/v1/messages/{message_id}/poll/vote",
        json={"option_ids": option_ids},
        headers=auth_headers(bob),
    )
    assert r.status_code == 422


async def test_vote_on_non_poll_message_rejected(client, paired):
    alice, bob = paired
    r = await client.post(
        "/api/v1/messages",
        json={"type": "text", "body": "not a poll", "client_message_id": str(uuid.uuid4())},
        headers=auth_headers(alice),
    )
    message_id = r.json()["id"]

    r = await client.put(
        f"/api/v1/messages/{message_id}/poll/vote",
        json={"option_ids": []},
        headers=auth_headers(bob),
    )
    assert r.status_code == 409


async def test_vote_after_poll_closed_is_rejected(client, paired):
    alice, bob = paired
    r = await client.post("/api/v1/messages", json=_poll_payload(), headers=auth_headers(alice))
    message_id = r.json()["id"]
    pizza_id = r.json()["poll"]["options"][0]["id"]

    r = await client.post(f"/api/v1/messages/{message_id}/poll/close", headers=auth_headers(alice))
    assert r.status_code == 200, r.text
    assert r.json()["poll"]["closed_at"] is not None

    r = await client.put(
        f"/api/v1/messages/{message_id}/poll/vote",
        json={"option_ids": [pizza_id]},
        headers=auth_headers(bob),
    )
    assert r.status_code == 409


async def test_close_poll_only_by_creator(client, paired):
    alice, bob = paired
    r = await client.post("/api/v1/messages", json=_poll_payload(), headers=auth_headers(alice))
    message_id = r.json()["id"]

    r = await client.post(f"/api/v1/messages/{message_id}/poll/close", headers=auth_headers(bob))
    assert r.status_code == 403

    r = await client.post(f"/api/v1/messages/{message_id}/poll/close", headers=auth_headers(alice))
    assert r.status_code == 200, r.text


async def test_close_poll_is_idempotent(client, paired):
    alice, _bob = paired
    r = await client.post("/api/v1/messages", json=_poll_payload(), headers=auth_headers(alice))
    message_id = r.json()["id"]

    r1 = await client.post(f"/api/v1/messages/{message_id}/poll/close", headers=auth_headers(alice))
    r2 = await client.post(f"/api/v1/messages/{message_id}/poll/close", headers=auth_headers(alice))
    assert r1.status_code == 200 and r2.status_code == 200
    assert r1.json()["poll"]["closed_at"] == r2.json()["poll"]["closed_at"]


async def test_close_on_non_poll_message_rejected(client, paired):
    alice, _bob = paired
    r = await client.post(
        "/api/v1/messages",
        json={"type": "text", "body": "not a poll", "client_message_id": str(uuid.uuid4())},
        headers=auth_headers(alice),
    )
    message_id = r.json()["id"]

    r = await client.post(f"/api/v1/messages/{message_id}/poll/close", headers=auth_headers(alice))
    assert r.status_code == 409


async def _send_media(client, user, kind: str, **fields) -> dict:
    filename, content, mime_type = {
        "image": ("one.jpg", b"fake image bytes", "image/jpeg"),
        "video": ("clip.mp4", b"fake video bytes", "video/mp4"),
        "document": ("doc.pdf", b"%PDF-1.4 fake", "application/pdf"),
        "voice": ("note.m4a", b"fake audio bytes", "audio/mp4"),
    }[kind]
    r = await client.post(
        "/api/v1/media",
        files={"file": (filename, content, mime_type)},
        data={"category": f"message_{kind}"},
        headers=auth_headers(user),
    )
    assert r.status_code == 201, r.text
    r = await client.post(
        "/api/v1/messages",
        json={"type": kind, "media_id": r.json()["id"], "client_message_id": str(uuid.uuid4()), **fields},
        headers=auth_headers(user),
    )
    assert r.status_code == 201, r.text
    return r.json()


@pytest.mark.parametrize("kind", ["image", "video", "document"])
async def test_media_text_can_be_sent_added_changed_and_removed(client, paired, kind):
    alice, bob = paired
    assert (await _send_media(client, alice, kind, body="with text"))["body"] == "with text"

    # Sent without text, the way all media was before this existed.
    message = await _send_media(client, alice, kind)
    url = f"/api/v1/messages/{message['id']}"
    for sent, stored in (("added", "added"), ("changed", "changed"), ("", None)):
        r = await client.patch(url, json={"body": sent}, headers=auth_headers(alice))
        assert r.status_code == 200, r.text
        assert r.json()["body"] == stored
        assert r.json()["edited_at"] is not None
        assert r.json()["media_id"] == message["media_id"]

    r = await client.patch(url, json={"body": "not mine"}, headers=auth_headers(bob))
    assert r.status_code == 403


async def test_edit_still_rejects_empty_text_and_voice_notes(client, paired):
    alice, _bob = paired
    r = await client.post(
        "/api/v1/messages",
        json={"type": "text", "body": "hello", "client_message_id": str(uuid.uuid4())},
        headers=auth_headers(alice),
    )
    text_url = f"/api/v1/messages/{r.json()['id']}"
    for body in ("", "   "):
        r = await client.patch(text_url, json={"body": body}, headers=auth_headers(alice))
        assert r.status_code == 422

    voice = await _send_media(client, alice, "voice")
    r = await client.patch(f"/api/v1/messages/{voice['id']}", json={"body": "x"}, headers=auth_headers(alice))
    assert r.status_code == 409


async def test_reply_to_whole_album(client, paired):
    alice, bob = paired
    group_id = str(uuid.uuid4())
    first = await _send_media(client, alice, "image", media_group_id=group_id)
    await _send_media(client, alice, "video", media_group_id=group_id)

    def reply(**fields):
        return client.post(
            "/api/v1/messages",
            json={"type": "text", "body": "nice", "client_message_id": str(uuid.uuid4()), **fields},
            headers=auth_headers(bob),
        )

    r = await reply(reply_to_id=first["id"], reply_to_media_group_id=group_id)
    assert r.status_code == 201, r.text
    assert r.json()["reply_to_id"] == first["id"]
    assert r.json()["reply_to_media_group_id"] == group_id

    # Replying to just one of its photos stays an ordinary reply.
    r = await reply(reply_to_id=first["id"])
    assert r.json()["reply_to_media_group_id"] is None

    r = await reply(reply_to_id=first["id"], reply_to_media_group_id=str(uuid.uuid4()))
    assert r.status_code == 422
    r = await reply(reply_to_media_group_id=group_id)
    assert r.status_code == 422
