from tests.conftest import auth_headers


async def _upload_background(client, user, *, category="chat_background"):
    r = await client.post(
        "/api/v1/media",
        files={"file": ("bg.webp", b"fake image bytes", "image/webp")},
        data={"category": category},
        headers=auth_headers(user),
    )
    assert r.status_code == 201, r.text
    return r.json()["id"]


async def test_chat_background_requires_pairing(client, alice):
    r = await client.get("/api/v1/chat-background", headers=auth_headers(alice))
    assert r.status_code == 409


async def test_chat_background_defaults_to_none(client, paired):
    alice, _bob = paired
    r = await client.get("/api/v1/chat-background", headers=auth_headers(alice))
    assert r.status_code == 200, r.text
    assert r.json()["kind"] == "none"
    assert r.json()["updated_at"] is None


async def test_preset_set_by_one_partner_is_seen_by_the_other(client, paired):
    alice, bob = paired
    r = await client.put(
        "/api/v1/chat-background", json={"kind": "preset", "preset_key": "night_01"}, headers=auth_headers(alice)
    )
    assert r.status_code == 200, r.text

    r = await client.get("/api/v1/chat-background", headers=auth_headers(bob))
    body = r.json()
    assert body["kind"] == "preset"
    assert body["preset_key"] == "night_01"
    assert body["updated_by"] == alice["id"]

    # Last write wins, from either side.
    r = await client.put("/api/v1/chat-background", json={"kind": "none"}, headers=auth_headers(bob))
    assert r.status_code == 200, r.text
    r = await client.get("/api/v1/chat-background", headers=auth_headers(alice))
    assert r.json()["kind"] == "none"
    assert r.json()["preset_key"] is None


async def test_preset_requires_key(client, paired):
    alice, _bob = paired
    r = await client.put("/api/v1/chat-background", json={"kind": "preset"}, headers=auth_headers(alice))
    assert r.status_code == 422


async def test_custom_background_downloadable_by_partner(client, paired):
    alice, bob = paired
    media_id = await _upload_background(client, alice)
    r = await client.put(
        "/api/v1/chat-background", json={"kind": "custom", "media_id": media_id}, headers=auth_headers(alice)
    )
    assert r.status_code == 200, r.text

    r = await client.get("/api/v1/chat-background", headers=auth_headers(bob))
    assert r.json()["kind"] == "custom"
    assert r.json()["media_id"] == media_id
    r = await client.get(f"/api/v1/media/{media_id}", headers=auth_headers(bob))
    assert r.status_code == 200


async def test_custom_rejects_wrong_category_and_foreign_media(client, paired):
    alice, bob = paired
    wrong = await _upload_background(client, alice, category="message_image")
    r = await client.put(
        "/api/v1/chat-background", json={"kind": "custom", "media_id": wrong}, headers=auth_headers(alice)
    )
    assert r.status_code == 422

    bobs = await _upload_background(client, bob)
    r = await client.put(
        "/api/v1/chat-background", json={"kind": "custom", "media_id": bobs}, headers=auth_headers(alice)
    )
    assert r.status_code == 403


async def test_replacing_custom_deletes_old_upload(client, paired):
    alice, _bob = paired
    first = await _upload_background(client, alice)
    await client.put("/api/v1/chat-background", json={"kind": "custom", "media_id": first}, headers=auth_headers(alice))
    await client.put(
        "/api/v1/chat-background", json={"kind": "preset", "preset_key": "rain_01"}, headers=auth_headers(alice)
    )
    r = await client.get(f"/api/v1/media/{first}", headers=auth_headers(alice))
    assert r.status_code == 404
