from fastapi import APIRouter, Depends
from fastapi.responses import Response

from app.core.deps import require_paired
from app.core.exceptions import NotFoundError
from app.models.user import User
from app.schemas.site import SiteOut
from app.services import site_service

router = APIRouter(prefix="/site", tags=["site"])


@router.get("", response_model=SiteOut)
async def get_site(current_user: User = Depends(require_paired)) -> SiteOut:
    """The couple's own website, if one is configured. "Not configured" is a normal answer (all
    fields null), not a 404, so the app can tell it apart from a server too old to have this."""
    site = site_service.get_site()
    if site is None:
        return SiteOut()
    return SiteOut(url=site.url, name=site.name, icon_version=site.icon_version)


@router.get("/icon")
async def get_site_icon(current_user: User = Depends(require_paired)) -> Response:
    content = await site_service.get_icon()
    if content is None:
        raise NotFoundError("no icon available")
    return Response(content, media_type="image/png", headers={"Cache-Control": "private, max-age=86400"})
