from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import get_db, require_paired
from app.models.user import User
from app.schemas.chat_background import ChatBackgroundOut, ChatBackgroundUpdate
from app.services import chat_background_service

router = APIRouter(prefix="/chat-background", tags=["chat-background"])


@router.get("", response_model=ChatBackgroundOut)
async def get_chat_background(
    current_user: User = Depends(require_paired), db: AsyncSession = Depends(get_db)
) -> ChatBackgroundOut:
    return await chat_background_service.get_background(db, current_user)


@router.put("", response_model=ChatBackgroundOut)
async def set_chat_background(
    payload: ChatBackgroundUpdate,
    current_user: User = Depends(require_paired),
    db: AsyncSession = Depends(get_db),
) -> ChatBackgroundOut:
    return await chat_background_service.set_background(db, current_user, payload)
