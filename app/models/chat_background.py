import enum
import uuid

from sqlalchemy import CheckConstraint, ForeignKey, String, UniqueConstraint
from sqlalchemy import Enum as SAEnum
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.models.mixins import CreatedAtMixin, UpdatedAtMixin, UUIDPrimaryKeyMixin


class ChatBackgroundKind(str, enum.Enum):
    NONE = "none"
    PRESET = "preset"
    CUSTOM = "custom"


class ChatBackground(UUIDPrimaryKeyMixin, CreatedAtMixin, UpdatedAtMixin, Base):
    """The wallpaper behind the couple's conversation, shared by both partners: whoever sets it
    last wins, and both apps show it. One row per pair, keyed by the two user ids in sorted order
    ([user_low_id] < [user_high_id]) so either partner resolves the same row.

    PRESET stores only [preset_key]; the images themselves ship inside the app. CUSTOM points at
    a CHAT_BACKGROUND media asset ([media_id]) uploaded by whoever chose it; the partner
    downloads it through the normal /media/{id}/download route (owner-or-partner access)."""

    __tablename__ = "chat_backgrounds"
    __table_args__ = (
        UniqueConstraint("user_low_id", "user_high_id", name="uq_chat_backgrounds_pair"),
        CheckConstraint("user_low_id < user_high_id", name="ck_chat_backgrounds_pair_order"),
    )

    user_low_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    user_high_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    kind: Mapped[ChatBackgroundKind] = mapped_column(
        SAEnum(ChatBackgroundKind, name="chat_background_kind", values_callable=lambda e: [m.value for m in e]),
        nullable=False,
        default=ChatBackgroundKind.NONE,
    )
    preset_key: Mapped[str | None] = mapped_column(String(64), nullable=True)
    media_id: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("media_assets.id", ondelete="SET NULL"), nullable=True
    )
    updated_by: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
