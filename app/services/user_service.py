import uuid
from datetime import date

from fastapi import UploadFile
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.insight import Insight
from app.models.media_asset import MediaCategory
from app.models.user import Gender, User
from app.repositories import (
    feature_tour_seen_repo,
    insight_repo,
    insight_seen_repo,
    media_asset_repo,
    user_repo,
    whats_new_seen_repo,
)
from app.services import media_service, notification_service
from app.storage import files as storage

# Silent data push: the app refreshes its cached profile photos and shows no notification.
PROFILE_UPDATED_PUSH = {"type": "profile_updated"}


async def update_profile(
    db: AsyncSession,
    user: User,
    *,
    display_name: str | None,
    first_name: str | None = None,
    last_name: str | None = None,
    gender: Gender | None = None,
    birthday_date: date | None = None,
    birthday_message: str | None = None,
) -> User:
    if display_name is not None:
        user.display_name = display_name
    if first_name is not None:
        user.first_name = first_name
    if last_name is not None:
        user.last_name = last_name
    if gender is not None:
        user.gender = gender
    if birthday_date is not None:
        user.birthday_date = birthday_date
    if birthday_message is not None:
        # "" is a valid, meaningful value here (clears it — no message shown on the partner's
        # popup), unlike every other field above where None-means-skip is the only distinction
        # that matters. The client always sends the current text explicitly when saving this
        # section, so None only ever means "this field wasn't touched by this request".
        user.birthday_message = birthday_message or None
    await db.commit()
    await db.refresh(user)
    return user


async def set_avatar(db: AsyncSession, user: User, upload_file: UploadFile) -> User:
    """Replaces the profile photo. The previous one is hard-deleted after the commit, so each
    account keeps at most one on disk. Both people are told: the partner so their app fetches the
    new photo, and the user themselves since the `set-avatar` CLI command changes it without their
    own app knowing. The event carries only the new media id; the app re-fetches from there."""
    old_media_id = user.avatar_media_id
    asset = await media_service.upload(db, user, category=MediaCategory.AVATAR, upload_file=upload_file)
    user.avatar_media_id = asset.id
    await db.flush()

    storage_paths: list[str] = []
    if old_media_id is not None:
        storage_paths = await media_service.delete_assets_with_thumbnails(db, [old_media_id])

    await db.commit()
    await db.refresh(user)
    for storage_path in storage_paths:
        await storage.delete_file(storage_path)

    for user_id in (user.id, user.partner_id):
        if user_id is not None:
            await notification_service.notify_user(
                user_id,
                "profile.updated",
                {"user_id": str(user.id), "avatar_media_id": str(asset.id)},
                fcm_data=PROFILE_UPDATED_PUSH,
            )
    return user


async def delete_account(db: AsyncSession, user: User) -> None:
    """"Destroy all data" in the client's Settings screen — the account itself, not just its
    data. `user_repo.delete`'s own doc comment covers why the DB side of this is a single
    statement (every `users.id` FK cascades except `partner_id`, which goes to `SET NULL`); this
    function's job is everything the cascade *can't* do:

    1. Capture `partner_id` before it's gone, to notify the survivor after.
    2. Sweep every media blob this user owns — cascade deletes the `media_assets` rows, never the
       file on disk, so those paths have to be captured and removed here.
    3. Delete the user (cascades everything else) and commit.
    4. Only then remove the on-disk files — after the DB commit succeeds, so a failure here
       leaves orphaned files (low-cost) rather than a rolled-back-but-partially-cleaned-up state.
    5. Reuse `pairing_service.unpair()`'s exact `pairing.updated` event/payload shape so the
       surviving partner's already-existing WS handler (`ServerPairingRepository`) picks this up
       with no client-side changes needed — from the partner's point of view, this looks exactly
       like the deleted user unpaired from them.
    """
    partner_id = user.partner_id
    assets = await media_asset_repo.list_for_owner(db, user.id)
    storage_paths = [asset.storage_path for asset in assets]

    await user_repo.delete(db, user)
    await db.commit()

    for storage_path in storage_paths:
        await storage.delete_file(storage_path)

    if partner_id is not None:
        await notification_service.notify_user(
            partner_id,
            "pairing.updated",
            {"paired": False, "partner": None},
            fcm_data={"type": "pairing_updated"},
        )


async def list_seen_tour_keys(db: AsyncSession, user: User) -> list[str]:
    return await feature_tour_seen_repo.list_tour_keys_for_user(db, user.id)


async def mark_tour_seen(db: AsyncSession, user: User, tour_key: str) -> None:
    await feature_tour_seen_repo.mark_seen(db, user.id, tour_key)


async def list_seen_whats_new_tags(db: AsyncSession, user: User) -> list[str]:
    return await whats_new_seen_repo.list_tags_for_user(db, user.id)


async def mark_whats_new_seen(db: AsyncSession, user: User, tag: str) -> None:
    await whats_new_seen_repo.mark_seen(db, user.id, tag)


async def list_unseen_insights(db: AsyncSession, user: User) -> list[Insight]:
    """Every enabled DIX AI insight visible to this account (global or targeted at just this
    account, see `insight_repo.list_visible_to`) that this account hasn't dismissed yet."""
    visible = await insight_repo.list_visible_to(db, user.id)
    seen_ids = set(await insight_seen_repo.list_seen_ids_for_user(db, user.id))
    return [insight for insight in visible if insight.id not in seen_ids]


async def mark_insight_seen(db: AsyncSession, user: User, insight_id: uuid.UUID) -> None:
    await insight_seen_repo.mark_seen(db, user.id, insight_id)
