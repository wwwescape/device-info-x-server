import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.chat_background import ChatBackground


def pair_key(user_id: uuid.UUID, partner_id: uuid.UUID) -> tuple[uuid.UUID, uuid.UUID]:
    """Sorted (low, high), so both partners resolve the same row."""
    return (user_id, partner_id) if user_id < partner_id else (partner_id, user_id)


async def get_for_pair(db: AsyncSession, user_id: uuid.UUID, partner_id: uuid.UUID) -> ChatBackground | None:
    low, high = pair_key(user_id, partner_id)
    result = await db.execute(
        select(ChatBackground).where(ChatBackground.user_low_id == low, ChatBackground.user_high_id == high)
    )
    return result.scalar_one_or_none()


async def create_for_pair(db: AsyncSession, user_id: uuid.UUID, partner_id: uuid.UUID) -> ChatBackground:
    low, high = pair_key(user_id, partner_id)
    row = ChatBackground(user_low_id=low, user_high_id=high)
    db.add(row)
    await db.flush()
    return row
