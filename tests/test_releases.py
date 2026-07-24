import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.services import release_service
from tests.conftest import auth_headers

pytestmark = pytest.mark.asyncio


async def test_latest_release_carries_the_builds_own_notes(
    client: AsyncClient, db_session: AsyncSession, paired
) -> None:
    alice, _bob = paired

    r = await client.get("/api/v1/releases/latest", headers=auth_headers(alice))
    assert r.status_code == 200
    assert r.json()["latest_build"] is None
    assert r.json()["update_notes"] == []

    await release_service.set_latest_build(db_session, "2026-12-28-0001", ["Text on\nphotos", "  ", "Album replies"])
    r = await client.get("/api/v1/releases/latest", headers=auth_headers(alice))
    assert r.json()["latest_build"] == "2026-12-28-0001"
    assert r.json()["update_notes"] == ["Text on photos", "Album replies"]

    # A new build recorded without notes must not keep the previous build's.
    await release_service.set_latest_build(db_session, "2026-12-29-0001", [])
    r = await client.get("/api/v1/releases/latest", headers=auth_headers(alice))
    assert r.json()["latest_build"] == "2026-12-29-0001"
    assert r.json()["update_notes"] == []
