from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.app_release import AppRelease


async def get_latest_release(db: AsyncSession) -> AppRelease | None:
    result = await db.execute(select(AppRelease).limit(1))
    return result.scalar_one_or_none()


async def set_latest_build(db: AsyncSession, build_timestamp: str, notes: list[str]) -> AppRelease:
    """Updates the single existing row in place if one exists, otherwise creates it — the CLI's
    `set-latest-build` command is the only caller, run by hand right after cutting a build (see
    `AppRelease`'s own doc comment for why this is a single row rather than a history table).

    `notes` always replaces what was there, even when empty: the previous build's notes would be
    wrong for this one."""
    # One point per line, so a line break inside a point can't become a second one.
    update_notes = "\n".join(point for note in notes if (point := " ".join(note.split()))) or None
    release = await get_latest_release(db)
    if release is not None:
        release.build_timestamp = build_timestamp
        release.update_notes = update_notes
    else:
        release = AppRelease(build_timestamp=build_timestamp, update_notes=update_notes)
        db.add(release)
    await db.commit()
    await db.refresh(release)
    return release
