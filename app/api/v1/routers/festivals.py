from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Depends
from fastapi.responses import FileResponse

from app.core.deps import require_paired
from app.core.exceptions import NotFoundError
from app.models.user import User
from app.schemas.festivals import FestivalListResponse, FestivalOut
from app.services import festival_service
from app.services.festival_service import Festival

router = APIRouter(prefix="/festivals", tags=["festivals"])


def _to_out(festival: Festival) -> FestivalOut:
    version = festival_service.icon_version(festival)
    return FestivalOut(
        name=festival.name,
        date=festival.date,
        wishes=festival.wishes,
        icon_path=f"festivals/icons/{festival.year}/{festival.icon}?v={version}" if version else None,
    )


@router.get("", response_model=FestivalListResponse)
async def list_festivals(current_user: User = Depends(require_paired)) -> FestivalListResponse:
    """Every festival still to come, so the app can keep them for when it's offline."""
    # A day of slack: it can still be yesterday where the user is.
    since = datetime.now(UTC).date() - timedelta(days=1)
    return FestivalListResponse(items=[_to_out(f) for f in festival_service.load_festivals() if f.date >= since])


@router.get("/icons/{year}/{icon}")
async def get_festival_icon(
    year: str,
    icon: str,
    current_user: User = Depends(require_paired),
) -> FileResponse:
    path = festival_service.icon_path(year, icon)
    if path is None:
        raise NotFoundError("icon not found")
    return FileResponse(path, media_type="image/png", headers={"Cache-Control": "private, max-age=2592000"})
