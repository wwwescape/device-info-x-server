import json
import logging
import os
from datetime import UTC, datetime, timedelta

import pytest

from app.core.config import get_settings
from app.services import festival_service
from tests.conftest import auth_headers

_PNG = b"\x89PNG\r\n\x1a\nfake"


def _entry(name: str, date: str = "2027-01-26", **extra) -> dict:
    return {"name": name, "date": date, "wishes": f"Happy {name}!", **extra}


@pytest.fixture
def festivals(tmp_path, monkeypatch):
    """Points the service at a temp assets folder; the returned helper writes a year's file."""
    monkeypatch.setattr(get_settings(), "assets_root", str(tmp_path))
    monkeypatch.setattr(festival_service, "_cache", [])
    monkeypatch.setattr(festival_service, "_cache_signature", None)
    root = tmp_path / "festivals"

    class Helper:
        def put(self, year: str, content: object) -> None:
            (root / year).mkdir(parents=True, exist_ok=True)
            text = content if isinstance(content, str) else json.dumps(content)
            (root / year / f"{year}.json").write_text(text, encoding="utf-8")

        def put_icon(self, year: str, name: str) -> None:
            (root / year / "icons").mkdir(parents=True, exist_ok=True)
            (root / year / "icons" / name).write_bytes(_PNG)

        def path(self, year: str):
            return root / year / f"{year}.json"

    return Helper()


def _names() -> list[str]:
    return [festival.name for festival in festival_service.load_festivals()]


async def test_requires_pairing(client, alice, festivals):
    for path in ("/api/v1/festivals", "/api/v1/festivals/icons/2027/diwali"):
        assert (await client.get(path, headers=auth_headers(alice))).status_code == 409


async def test_empty_without_a_folder(client, paired, festivals):
    alice, _bob = paired
    r = await client.get("/api/v1/festivals", headers=auth_headers(alice))
    assert r.status_code == 200
    assert r.json() == {"items": []}


async def test_lists_upcoming_festivals_with_their_icons(client, paired, festivals):
    alice, _bob = paired
    today = datetime.now(UTC).date()
    year = str(today.year)
    festivals.put(
        year,
        [
            _entry("Later", (today + timedelta(days=40)).isoformat(), icon="missing"),
            _entry("Today", today.isoformat(), icon="diwali"),
            _entry("Past", (today - timedelta(days=5)).isoformat()),
        ],
    )
    festivals.put_icon(year, "diwali.png")

    r = await client.get("/api/v1/festivals", headers=auth_headers(alice))
    items = r.json()["items"]
    assert [item["name"] for item in items] == ["Today", "Later"]
    assert items[0]["wishes"] == "Happy Today!"
    assert items[1]["icon_path"] is None

    icon = await client.get(f"/api/v1/{items[0]['icon_path']}", headers=auth_headers(alice))
    assert icon.status_code == 200
    assert icon.headers["content-type"] == "image/png"
    assert icon.content == _PNG


async def test_malformed_icon_requests_are_404(client, paired, festivals):
    alice, _bob = paired
    festivals.put_icon("2027", "diwali.png")
    for path in ("2027/missing", "2026/diwali", "27/diwali", "2027/..%2F2027", "2027/diwali.png"):
        r = await client.get(f"/api/v1/festivals/icons/{path}", headers=auth_headers(alice))
        assert r.status_code == 404, path


def test_years_are_merged_and_other_folders_ignored(festivals):
    festivals.put("2027", [_entry("B", "2027-01-01")])
    festivals.put("2026", [_entry("A", "2026-12-31")])
    festivals.put("old", [_entry("C")])
    assert _names() == ["A", "B"]


def test_a_single_object_and_a_byte_order_mark_are_accepted(festivals):
    festivals.put("2027", "\ufeff" + json.dumps(_entry("Republic Day")))
    assert _names() == ["Republic Day"]


def test_bad_entries_are_skipped_one_by_one(festivals, caplog):
    festivals.put(
        "2027",
        [
            _entry("Good"),
            {"name": "No date", "wishes": "x"},
            _entry("Bad date", "26-01-2027"),
            _entry("x" * 129),
            _entry(" "),
            "not an object",
        ],
    )
    with caplog.at_level(logging.WARNING, logger=festival_service.logger.name):
        assert _names() == ["Good"]
    assert "No date" in caplog.text


@pytest.mark.parametrize("content", ["{ not json", '"text"', "5"])
def test_an_unreadable_file_does_not_affect_other_years(festivals, content):
    festivals.put("2026", [_entry("A", "2026-12-31")])
    festivals.put("2027", content)
    assert _names() == ["A"]


@pytest.mark.parametrize("icon, expected", [("diwali", "diwali"), ("diwali.png", "diwali"), ("../x", None), ("", None)])
def test_icon_names(festivals, icon, expected):
    festivals.put("2027", [_entry("A", icon=icon)])
    assert festival_service.load_festivals()[0].icon == expected


def test_edits_are_picked_up_and_unchanged_files_are_not_reread(festivals, monkeypatch):
    festivals.put("2027", [_entry("Before")])
    assert _names() == ["Before"]
    reads = []
    real_read = festival_service._read_year
    monkeypatch.setattr(festival_service, "_read_year", lambda *args: reads.append(args) or real_read(*args))
    assert _names() == ["Before"]
    assert reads == []

    festivals.put("2027", [_entry("After!")])
    os.utime(festivals.path("2027"), (1, 1))
    assert _names() == ["After!"]
    assert len(reads) == 1
