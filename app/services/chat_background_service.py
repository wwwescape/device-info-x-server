from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import ForbiddenError, NotFoundError, ValidationError
from app.models.chat_background import ChatBackground, ChatBackgroundKind
from app.models.media_asset import MediaCategory
from app.models.user import User
from app.repositories import chat_background_repo, media_asset_repo
from app.schemas.chat_background import ChatBackgroundOut, ChatBackgroundUpdate
from app.services import media_service, notification_service
from app.storage import files as storage


def _to_out(row: ChatBackground | None) -> ChatBackgroundOut:
    if row is None:
        return ChatBackgroundOut(kind=ChatBackgroundKind.NONE)
    return ChatBackgroundOut(
        kind=row.kind,
        preset_key=row.preset_key,
        media_id=row.media_id,
        updated_by=row.updated_by,
        updated_at=row.updated_at,
    )


async def get_background(db: AsyncSession, current_user: User) -> ChatBackgroundOut:
    assert current_user.partner_id is not None  # require_paired
    row = await chat_background_repo.get_for_pair(db, current_user.id, current_user.partner_id)
    return _to_out(row)


async def set_background(db: AsyncSession, current_user: User, payload: ChatBackgroundUpdate) -> ChatBackgroundOut:
    """Last write wins. The previous custom upload (if it's being replaced) is hard-deleted after
    the commit, so at most one custom wallpaper per couple is ever kept on disk. The partner is
    told over WS (or a silent FCM data push when offline); the app also re-fetches on open."""
    partner_id = current_user.partner_id
    assert partner_id is not None  # require_paired

    preset_key = None
    media_id = None
    if payload.kind == ChatBackgroundKind.PRESET:
        if not payload.preset_key:
            raise ValidationError("preset_key is required for a preset background")
        preset_key = payload.preset_key
    elif payload.kind == ChatBackgroundKind.CUSTOM:
        if payload.media_id is None:
            raise ValidationError("media_id is required for a custom background")
        asset = await media_asset_repo.get_by_id(db, payload.media_id)
        if asset is None:
            raise NotFoundError("media not found")
        if asset.owner_id != current_user.id:
            raise ForbiddenError("not authorized to use this media")
        if asset.category != MediaCategory.CHAT_BACKGROUND:
            raise ValidationError("media must be uploaded with category chat_background")
        media_id = asset.id

    row = await chat_background_repo.get_for_pair(db, current_user.id, partner_id)
    if row is None:
        row = await chat_background_repo.create_for_pair(db, current_user.id, partner_id)
    old_media_id = row.media_id

    row.kind = payload.kind
    row.preset_key = preset_key
    row.media_id = media_id
    row.updated_by = current_user.id

    storage_paths: list[str] = []
    if old_media_id is not None and old_media_id != media_id:
        storage_paths = await media_service.delete_assets_with_thumbnails(db, [old_media_id])

    await db.commit()
    await db.refresh(row)
    for storage_path in storage_paths:
        await storage.delete_file(storage_path)

    out = _to_out(row)
    await notification_service.notify_user(
        partner_id,
        "chat_background.updated",
        {"chat_background": out.model_dump(mode="json")},
        fcm_data={"type": "chat_background_updated"},
    )
    return out
