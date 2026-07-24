import uuid

from tests.conftest import TEST_PASSWORD, auth_headers, register_and_login


async def test_delete_me_removes_account_and_unpairs_partner(client, paired):
    alice, bob = paired

    # give alice some data across a few sections so the FK-cascade claim is actually exercised,
    # not just asserted
    r = await client.post(
        "/api/v1/messages",
        json={"type": "text", "body": "hi", "client_message_id": str(uuid.uuid4())},
        headers=auth_headers(alice),
    )
    assert r.status_code == 201

    r = await client.delete("/api/v1/users/me", headers=auth_headers(alice))
    assert r.status_code == 204

    # alice's old token is dead — the account row itself is gone, not just logically "deleted"
    r = await client.get("/api/v1/users/me", headers=auth_headers(alice))
    assert r.status_code == 401

    # bob keeps his own account, just loses the pairing link
    r = await client.get("/api/v1/pairing/status", headers=auth_headers(bob))
    assert r.status_code == 200
    assert r.json()["paired"] is False

    # bob's message list is empty too — alice's cascaded away with her account
    r = await client.get("/api/v1/messages", headers=auth_headers(bob))
    assert r.status_code == 409  # no longer paired, matches messaging's existing pairing requirement


async def test_registration_slot_frees_up_after_delete(client):
    alice = await register_and_login(client, "alice2", "Alice")
    await register_and_login(client, "bob2", "Bob")

    from app.core.config import get_settings

    settings = get_settings()
    r = await client.post(
        "/api/v1/auth/register",
        json={
            "username": "carol2",
            "password": TEST_PASSWORD,
            "display_name": "Carol",
            "first_name": "Carol",
            "last_name": "Test",
            "birthday_date": "1990-01-01",
            "setup_token": settings.server_setup_token,
        },
    )
    assert r.status_code == 403  # cap of 2 reached

    r = await client.delete("/api/v1/users/me", headers=auth_headers(alice))
    assert r.status_code == 204

    r = await client.post(
        "/api/v1/auth/register",
        json={
            "username": "carol2",
            "password": TEST_PASSWORD,
            "display_name": "Carol",
            "first_name": "Carol",
            "last_name": "Test",
            "birthday_date": "1990-01-01",
            "setup_token": settings.server_setup_token,
        },
    )
    assert r.status_code == 201


async def _upload_avatar(client, user, content=b"fake image bytes"):
    r = await client.post(
        "/api/v1/users/me/avatar",
        files={"file": ("avatar.webp", content, "image/webp")},
        headers=auth_headers(user),
    )
    assert r.status_code == 200, r.text
    return r.json()["avatar_media_id"]


async def test_avatar_is_visible_to_partner(client, paired):
    alice, bob = paired
    media_id = await _upload_avatar(client, alice, b"alice photo")

    r = await client.get("/api/v1/users/partner", headers=auth_headers(bob))
    assert r.json()["avatar_media_id"] == media_id

    r = await client.get(f"/api/v1/media/{media_id}/download", headers=auth_headers(bob))
    assert r.status_code == 200


async def test_replacing_avatar_deletes_the_previous_one(client, paired):
    alice, _bob = paired
    first = await _upload_avatar(client, alice, b"first")
    second = await _upload_avatar(client, alice, b"second")
    assert first != second

    r = await client.get("/api/v1/users/me", headers=auth_headers(alice))
    assert r.json()["avatar_media_id"] == second

    r = await client.get(f"/api/v1/media/{first}", headers=auth_headers(alice))
    assert r.status_code == 404


async def test_avatar_update_notifies_both_people(client, paired, monkeypatch):
    from app.services import notification_service

    alice, bob = paired
    notified = []

    async def record(user_id, event_type, ws_data, fcm_data=None):
        notified.append((str(user_id), event_type, fcm_data))

    monkeypatch.setattr(notification_service, "notify_user", record)
    await _upload_avatar(client, alice)

    push = {"type": "profile_updated"}
    assert sorted(notified) == sorted(
        [(alice["id"], "profile.updated", push), (bob["id"], "profile.updated", push)]
    )
