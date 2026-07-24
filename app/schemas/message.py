import uuid
from datetime import datetime

from pydantic import BaseModel, Field

from app.models.message import MessageType

# WhatsApp's own bounds — a poll needs at least 2 options to mean anything, and a hard cap keeps
# a poll bubble from growing unboundedly tall.
MIN_POLL_OPTIONS = 2
MAX_POLL_OPTIONS = 12


class PollOptionCreate(BaseModel):
    text: str = Field(min_length=1, max_length=200)


class PollCreate(BaseModel):
    options: list[PollOptionCreate] = Field(min_length=MIN_POLL_OPTIONS, max_length=MAX_POLL_OPTIONS)
    allows_multiple: bool = False


class MessageCreate(BaseModel):
    type: MessageType
    body: str | None = Field(default=None, max_length=8000)
    media_id: uuid.UUID | None = None
    reply_to_id: uuid.UUID | None = None
    # Lets the Android client retry a send after a dropped response without
    # risking a duplicate message; the server treats a repeat as a no-op.
    client_message_id: uuid.UUID
    # Poll-only — the question itself is carried in `body` above (already free-form, type-
    # agnostic text on every message type), this is just the option list + settings.
    poll: PollCreate | None = None
    # LOCATION-only — a one-time GPS snapshot captured at send time.
    location_lat: float | None = None
    location_lng: float | None = None
    # Client-generated, shared across every sibling IMAGE/VIDEO message in one multi-select send —
    # groups them into one "album" client-side. Absent/null on every other message type.
    media_group_id: uuid.UUID | None = None
    # Set only when replying to a whole album: the album's media_group_id, alongside a
    # reply_to_id pointing at one of its items.
    reply_to_media_group_id: uuid.UUID | None = None


class MessageUpdate(BaseModel):
    # May be empty for a photo/video/document, which removes its text — edit_message still
    # rejects an empty body on a text message.
    body: str = Field(max_length=8000)


class PollVoteUpdate(BaseModel):
    """The voter's complete current selection, not an incremental toggle — the server replaces
    whatever this voter had selected before with exactly this set. Simpler and less error-prone
    than separate add/remove-vote endpoints, and matches how a single-select poll's "tap a
    different option to move your vote" already reads as one full state to set, not two events."""

    option_ids: list[uuid.UUID]


class MessageIdsBulk(BaseModel):
    """Bulk read/delivered receipts — one request instead of one per unread message."""

    message_ids: list[uuid.UUID] = Field(min_length=1, max_length=500)


class ReactionCreate(BaseModel):
    emoji: str = Field(min_length=1, max_length=16)


class ReactionOut(BaseModel):
    user_id: uuid.UUID
    emoji: str


class PollOptionOut(BaseModel):
    id: uuid.UUID
    text: str
    order_index: int
    vote_count: int
    voted_by: list[uuid.UUID]


class PollOut(BaseModel):
    allows_multiple: bool
    closed_at: datetime | None
    options: list[PollOptionOut]


class MessageOut(BaseModel):
    id: uuid.UUID
    sender_id: uuid.UUID
    type: MessageType
    body: str | None
    media_id: uuid.UUID | None
    reply_to_id: uuid.UUID | None
    client_message_id: uuid.UUID
    edited_at: datetime | None
    deleted_at: datetime | None
    read_at: datetime | None
    delivered_at: datetime | None
    is_pinned: bool
    pinned_at: datetime | None
    created_at: datetime
    # Bumped by every change to the message row itself (edit/delete/restore/pin/read/delivered) —
    # the client's stale-write guard and `changed_after` sync cursor. Not bumped by reactions,
    # stars or poll votes (separate tables).
    updated_at: datetime | None = None
    reactions: list[ReactionOut] = []
    is_starred_by_me: bool = False
    link_preview_url: str | None = None
    link_preview_title: str | None = None
    link_preview_description: str | None = None
    link_preview_media_id: uuid.UUID | None = None
    poll: PollOut | None = None
    location_lat: float | None = None
    location_lng: float | None = None
    media_group_id: uuid.UUID | None = None
    reply_to_media_group_id: uuid.UUID | None = None


class MessagePage(BaseModel):
    items: list[MessageOut]
