import io
import json

import pytest
from PIL import Image

from app.core.config import get_settings
from app.services import link_preview_service, site_service
from tests.conftest import auth_headers

_URL = "https://example.com/us/"


def _image(size: int, color: str = "red", fmt: str = "PNG") -> bytes:
    output = io.BytesIO()
    Image.new("RGB", (size, size), color).save(output, format=fmt)
    return output.getvalue()


@pytest.fixture
def site(tmp_path, monkeypatch):
    """Points the settings at a temp assets folder and stubs out the network; the returned helper
    writes the tile's files, and `fetched` lists every image URL the service asked for."""
    monkeypatch.setattr(get_settings(), "assets_root", str(tmp_path))
    monkeypatch.setattr(site_service, "_favicon", None)
    monkeypatch.setattr(site_service, "_last_warning", None)
    folder = tmp_path / "custom-tile"
    folder.mkdir()

    class Helper:
        def __init__(self) -> None:
            self.html = b""
            self.images: dict[str, bytes] = {}
            self.fetched: list[str] = []

        def configure(self, url: str, name: str = "") -> None:
            self.write(json.dumps({"site_url": url, "site_name": name}))

        def write(self, text: str) -> None:
            (folder / "custom-tile.json").write_text(text, encoding="utf-8")

        def put_icon(self, content: bytes) -> None:
            (folder / "icon.png").write_bytes(content)

    helper = Helper()

    async def fetch_html(url: str):
        return (helper.html, url)

    async def fetch_image(url: str):
        helper.fetched.append(url)
        content = helper.images.get(url)
        return (content, "image/png") if content else (None, None)

    monkeypatch.setattr(link_preview_service, "fetch_html", fetch_html)
    monkeypatch.setattr(link_preview_service, "fetch_image", fetch_image)
    return helper


async def test_requires_pairing(client, alice, site):
    for path in ("/api/v1/site", "/api/v1/site/icon"):
        assert (await client.get(path, headers=auth_headers(alice))).status_code == 409


async def test_not_configured(client, paired, site):
    alice, _bob = paired
    r = await client.get("/api/v1/site", headers=auth_headers(alice))
    assert r.status_code == 200
    assert r.json() == {"url": None, "name": None, "icon_version": None}
    assert (await client.get("/api/v1/site/icon", headers=auth_headers(alice))).status_code == 404


async def test_url_only_and_with_name(client, paired, site):
    alice, _bob = paired
    site.configure(_URL)
    r = await client.get("/api/v1/site", headers=auth_headers(alice))
    assert r.json()["url"] == _URL
    assert r.json()["name"] is None

    site.configure(_URL, " A & B ")
    r = await client.get("/api/v1/site", headers=auth_headers(alice))
    assert r.json()["name"] == "A & B"


@pytest.mark.parametrize(
    "url", ["http://example.com/", "example.com", "https://", "https://u:p@example.com/", "file:///x"]
)
def test_unusable_urls_are_ignored(site, url):
    site.configure(url)
    assert site_service.get_site() is None


@pytest.mark.parametrize("text", ["", "{ not json", "[]", "{}", '{"site_url": 5}', '{"site_name": "A & B"}'])
def test_a_broken_file_means_no_site(site, text):
    site.write(text)
    assert site_service.get_site() is None


def test_name_is_optional_and_a_byte_order_mark_is_accepted(site):
    site.write('\ufeff{"site_url": "https://example.com/us/"}')
    assert site_service.get_site().url == _URL
    assert site_service.get_site().name is None


async def test_icon_file_wins_over_the_favicon(client, paired, site):
    alice, _bob = paired
    site.configure(_URL)
    without_file = site_service.get_site().icon_version
    site.put_icon(_image(400))
    assert site_service.get_site().icon_version != without_file

    r = await client.get("/api/v1/site/icon", headers=auth_headers(alice))
    assert r.status_code == 200
    assert r.headers["content-type"] == "image/png"
    assert Image.open(io.BytesIO(r.content)).size == (192, 192)  # scaled down
    assert site.fetched == []


async def test_largest_favicon_is_used_and_cached(site):
    site.configure(_URL)
    site.html = (
        b'<link rel="icon" href="data:image/png;base64,AAAA">'
        b'<link rel="icon" href="vector.svg">'
        b'<link rel="icon" sizes="32x32" href="small.png">'
        b'<link rel="icon" sizes="192x192" href="big.png">'
    )
    site.images = {"https://example.com/us/big.png": _image(64), "https://example.com/us/small.png": _image(32)}
    first = await site_service.get_icon()
    assert Image.open(io.BytesIO(first)).size == (64, 64)
    assert await site_service.get_icon() == first
    assert site.fetched == ["https://example.com/us/big.png"]


async def test_falls_back_to_favicon_ico(site):
    site.configure(_URL)
    site.images = {"https://example.com/favicon.ico": _image(48, fmt="ICO")}
    assert await site_service.get_icon() is not None


async def test_unreadable_icons_give_none(site):
    site.configure(_URL)
    site.put_icon(b"not an image")
    site.images = {"https://example.com/favicon.ico": b"<html>login</html>"}
    assert await site_service.get_icon() is None


async def test_changing_the_site_drops_the_old_favicon(site):
    site.configure(_URL)
    site.images = {"https://example.com/favicon.ico": _image(32)}
    assert await site_service.get_icon() is not None
    site.configure("https://other.example/")
    assert await site_service.get_icon() is None
