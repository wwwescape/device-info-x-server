"""The couple's own website, shown as an optional custom tile in the app's Settings.

Configuration, not code — two files under the `assets_root` setting (a host bind-mount, see
docker-compose.yml), read on each request so an edit needs no restart:

    <assets_root>/custom-tile/custom-tile.json   {"site_url": "https://...", "site_name": "..."}
    <assets_root>/custom-tile/icon.png           optional

Without `icon.png`, the icon is the site's own favicon, fetched by this server (never by the
phones) and kept in memory for a day. A site behind a login only ever shows this server its login
page, favicon included — that's what the icon file is for.
"""

import asyncio
import hashlib
import io
import json
import logging
import re
import time
from dataclasses import dataclass
from html.parser import HTMLParser
from pathlib import Path

import httpx
from PIL import Image

from app.core.config import get_settings
from app.services import link_preview_service

logger = logging.getLogger(__name__)

_FAVICON_TTL_SECONDS = 24 * 60 * 60
# A failed fetch is retried much sooner, but not on every request.
_FAVICON_FAILURE_TTL_SECONDS = 10 * 60
_MAX_ICON_PIXELS = 4096 * 4096
_ICON_SIZE = 192
_MAX_FAVICON_ATTEMPTS = 3


@dataclass(frozen=True)
class Site:
    url: str
    name: str | None
    # Changes whenever the icon might have, so the app can cache the icon by it.
    icon_version: str


@dataclass(frozen=True)
class _CachedFavicon:
    site_url: str
    content: bytes | None
    expires_at: float


_favicon: _CachedFavicon | None = None
_favicon_lock = asyncio.Lock()
_last_warning: str | None = None


def _folder() -> Path:
    return Path(get_settings().assets_root) / "custom-tile"


def _warn(message: str) -> None:
    """Once per problem rather than on every request, so a typo isn't a silent failure."""
    global _last_warning
    if message != _last_warning:
        _last_warning = message
        logger.warning("custom-tile.json is ignored: %s", message)


def _config() -> tuple[str, str | None] | None:
    """The configured (address, name), or None if there's no usable `custom-tile.json`."""
    try:
        # utf-8-sig: Windows editors may add a byte order mark.
        raw = json.loads((_folder() / "custom-tile.json").read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as exc:
        _warn(str(exc))
        return None
    site_url = raw.get("site_url") if isinstance(raw, dict) else None
    if not isinstance(site_url, str) or not site_url.strip():
        _warn("site_url is missing")
        return None
    try:
        url = httpx.URL(site_url.strip())
        is_usable = url.scheme == "https" and bool(url.host) and not url.userinfo
    except httpx.InvalidURL:
        is_usable = False
    if not is_usable:
        _warn("site_url must be an https:// address without a username or password")
        return None
    name = raw.get("site_name")
    return str(url), (name.strip() or None) if isinstance(name, str) else None


def _icon_file() -> Path | None:
    path = _folder() / "icon.png"
    return path if path.is_file() and not path.is_symlink() else None


def get_site() -> Site | None:
    config = _config()
    if config is None:
        return None
    url, name = config
    icon = _icon_file()
    source = f"{url}|{icon.stat().st_mtime_ns if icon else 'favicon'}"
    return Site(
        url=url,
        name=name,
        icon_version=hashlib.sha256(source.encode()).hexdigest()[:12],
    )


async def get_icon() -> bytes | None:
    """The tile's icon as a PNG, or None if there's no site, or no usable icon for it."""
    config = _config()
    if config is None:
        return None
    url, _name = config
    icon = _icon_file()
    if icon is not None:
        content = await asyncio.to_thread(_to_png, await asyncio.to_thread(icon.read_bytes))
        if content is not None:
            return content
        logger.warning("custom-tile/icon.png isn't a readable image; using the site's favicon instead")
    return await _get_favicon(url)


async def _get_favicon(site_url: str) -> bytes | None:
    global _favicon
    # Held across the fetch, so both phones opening the app at once causes one fetch, not two.
    async with _favicon_lock:
        cached = _favicon
        if cached is not None and cached.site_url == site_url and time.monotonic() < cached.expires_at:
            return cached.content
        content = await _fetch_favicon(site_url)
        ttl = _FAVICON_TTL_SECONDS if content is not None else _FAVICON_FAILURE_TTL_SECONDS
        _favicon = _CachedFavicon(site_url, content, time.monotonic() + ttl)
        return content


async def _fetch_favicon(site_url: str) -> bytes | None:
    page = await link_preview_service.fetch_html(site_url)
    candidates: list[str] = []
    base_url = site_url
    if page is not None:
        html, base_url = page
        candidates = _icon_links(html)
    candidates.append("/favicon.ico")
    for href in candidates[:_MAX_FAVICON_ATTEMPTS]:
        try:
            icon_url = str(httpx.URL(base_url).join(href))
        except httpx.InvalidURL:
            continue
        content, _mime_type = await link_preview_service.fetch_image(icon_url)
        png = await asyncio.to_thread(_to_png, content) if content else None
        if png is not None:
            return png
    return None


class _IconLinkParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        # (size in pixels, href), in page order.
        self.links: list[tuple[int, str]] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag != "link":
            return
        attr_dict = {k: v for k, v in attrs if v is not None}
        rel = attr_dict.get("rel", "").lower().split()
        href = attr_dict.get("href", "").strip()
        # Pillow can't read SVG, and an inline `data:` icon can't be fetched.
        if not href or href.startswith("data:") or href.split("?")[0].endswith(".svg"):
            return
        is_touch_icon = "apple-touch-icon" in rel or "apple-touch-icon-precomposed" in rel
        if "icon" not in rel and not is_touch_icon:
            return
        size = re.match(r"(\d{1,5})x\d", attr_dict.get("sizes", "").lower())
        # An apple-touch-icon without a size is 180px by convention; a plain icon is usually tiny.
        self.links.append((int(size.group(1)) if size else 180 if is_touch_icon else 16, href))


def _icon_links(html: bytes) -> list[str]:
    """The page's icon links, largest first."""
    parser = _IconLinkParser()
    try:
        parser.feed(html.decode("utf-8", errors="ignore"))
    except Exception:
        logger.info("site favicon HTML parse failed")
    return [href for _size, href in sorted(parser.links, key=lambda link: link[0], reverse=True)]


def _to_png(content: bytes) -> bytes | None:
    """Re-encoded rather than passed through, so whatever the site serves (an .ico, something
    huge, or something that isn't an image) only ever reaches the app as a small PNG."""
    try:
        with Image.open(io.BytesIO(content)) as image:
            if image.width * image.height > _MAX_ICON_PIXELS:
                return None
            icon = image.convert("RGBA")
        icon.thumbnail((_ICON_SIZE, _ICON_SIZE))
        output = io.BytesIO()
        icon.save(output, format="PNG")
        return output.getvalue()
    except Exception as exc:  # Pillow raises many different types for malformed input.
        logger.info("site icon could not be read: %s", exc)
        return None
