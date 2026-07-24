import datetime
import uuid

from pydantic import BaseModel, Field

from app.models.chat_background import ChatBackgroundKind


class ChatBackgroundUpdate(BaseModel):
    kind: ChatBackgroundKind
    # Required for PRESET: the app's own stable key (e.g. "night_01"). Not checked against a
    # list here, so new bundled wallpapers need no server release; an app that doesn't know a
    # key just shows no wallpaper.
    preset_key: str | None = Field(default=None, max_length=64, pattern=r"^[a-z0-9_]+$")
    # Required for CUSTOM: a chat_background media asset the caller uploaded.
    media_id: uuid.UUID | None = None


class ChatBackgroundOut(BaseModel):
    kind: ChatBackgroundKind
    preset_key: str | None = None
    media_id: uuid.UUID | None = None
    updated_by: uuid.UUID | None = None
    # Null when the pair has never set one.
    updated_at: datetime.datetime | None = None
