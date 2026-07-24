"""The couple's festivals: a greeting popup in the app and a push on the day (see
`app.tasks.scheduler._sweep_holiday_events`).

Configuration, not code — files under the `assets_root` setting (a host bind-mount, see
docker-compose.yml), one folder per year:

    <assets_root>/festivals/2027/2027.json
    <assets_root>/festivals/2027/icons/diwali.png

The files are re-read only when one of them changes, so an edit needs no restart and the regular
sweep costs a few `stat` calls. Anything wrong with a file or an entry is logged and skipped: a
missed greeting is a minor miss, never worth failing a request or the sweep over.
"""

import json
import logging
import re
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from app.core.config import get_settings
from app.services.asset_pack_service import SEGMENT_PATTERN

logger = logging.getLogger(__name__)

_YEAR_PATTERN = re.compile(r"^\d{4}$")
# `holiday_event_notified.event_name`'s column length.
_MAX_NAME_LENGTH = 128


@dataclass(frozen=True)
class Festival:
    name: str
    date: date
    wishes: str
    # The folder the entry came from, whose `icons` folder its icon is in.
    year: str
    icon: str | None


_cache: list[Festival] = []
# (path, modified time, size) of every year file the cache was read from.
_cache_signature: tuple[tuple[str, int, int], ...] | None = None


def _root() -> Path:
    return Path(get_settings().assets_root) / "festivals"


def _year_files() -> list[tuple[str, Path]]:
    root = _root()
    if not root.is_dir():
        return []
    years = sorted(p.name for p in root.iterdir() if p.is_dir() and _YEAR_PATTERN.match(p.name))
    return [(year, root / year / f"{year}.json") for year in years]


def load_festivals() -> list[Festival]:
    """Every configured festival, by date; same-day ones keep their order in the file."""
    global _cache, _cache_signature
    try:
        files = [(year, path, path.stat()) for year, path in _year_files() if path.is_file()]
    except OSError:
        logger.warning("could not read the festivals folder", exc_info=True)
        return _cache
    signature = tuple((str(path), stat.st_mtime_ns, stat.st_size) for _year, path, stat in files)
    if signature != _cache_signature:
        festivals = [festival for year, path, _stat in files for festival in _read_year(year, path)]
        _cache = sorted(festivals, key=lambda festival: festival.date)
        _cache_signature = signature
    return _cache


def _read_year(year: str, path: Path) -> list[Festival]:
    try:
        # utf-8-sig: Windows editors may add a byte order mark.
        entries = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as exc:
        logger.warning("skipping %s: %s", path, exc)
        return []
    if isinstance(entries, dict):  # A single festival, not wrapped in a list.
        entries = [entries]
    if not isinstance(entries, list):
        logger.warning("skipping %s: expected a list of festivals", path)
        return []
    festivals = []
    for entry in entries:
        try:
            festivals.append(_parse(year, entry))
        except (KeyError, TypeError, ValueError, AttributeError) as exc:
            logger.warning("skipping an entry in %s (%r): %r", path, exc, entry)
    return festivals


def _parse(year: str, entry: dict) -> Festival:
    name = entry["name"].strip()
    wishes = entry["wishes"].strip()
    if not name or not wishes:
        raise ValueError("name and wishes can't be empty")
    if len(name) > _MAX_NAME_LENGTH:
        raise ValueError(f"name is longer than {_MAX_NAME_LENGTH} characters")
    icon = entry.get("icon")
    if icon is not None:
        icon = icon.strip().removesuffix(".png") or None
    if icon is not None and not SEGMENT_PATTERN.match(icon):
        # The festival itself is still fine; the app shows its generic icon.
        logger.warning("ignoring icon %r of %r: use lowercase letters, digits, '_' or '-'", icon, name)
        icon = None
    return Festival(name=name, date=date.fromisoformat(entry["date"]), wishes=wishes, year=year, icon=icon)


def icon_path(year: str, icon: str) -> Path | None:
    """The PNG for a festival's icon, or None if the names are malformed or there's no such file."""
    if not _YEAR_PATTERN.match(year) or not SEGMENT_PATTERN.match(icon):
        return None
    path = _root() / year / "icons" / f"{icon}.png"
    return path if path.is_file() and not path.is_symlink() else None


def icon_version(festival: Festival) -> str | None:
    """Changes whenever the festival's icon file does; None if it has no usable icon."""
    if festival.icon is None:
        return None
    path = icon_path(festival.year, festival.icon)
    return f"{path.stat().st_mtime_ns:x}" if path else None
