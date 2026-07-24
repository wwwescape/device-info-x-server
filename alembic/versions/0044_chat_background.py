"""shared chat background per pair

Adds the chat_backgrounds table (one row per couple) and the chat_background media category
used for custom wallpaper uploads.

Revision ID: 0044
Revises: 0043
Create Date: 2026-12-04

"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0044"
down_revision: str | None = "0043"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # ALTER TYPE ... ADD VALUE cannot run inside the transaction Alembic wraps migrations in.
    with op.get_context().autocommit_block():
        op.execute("ALTER TYPE media_category ADD VALUE IF NOT EXISTS 'chat_background'")

    kind = postgresql.ENUM("none", "preset", "custom", name="chat_background_kind", create_type=False)
    kind.create(op.get_bind(), checkfirst=True)

    op.create_table(
        "chat_backgrounds",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "user_low_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column(
            "user_high_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("kind", kind, nullable=False, server_default="none"),
        sa.Column("preset_key", sa.String(64), nullable=True),
        sa.Column(
            "media_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("media_assets.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "updated_by", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("user_low_id", "user_high_id", name="uq_chat_backgrounds_pair"),
        sa.CheckConstraint("user_low_id < user_high_id", name="ck_chat_backgrounds_pair_order"),
    )


def downgrade() -> None:
    op.drop_table("chat_backgrounds")
    postgresql.ENUM(name="chat_background_kind").drop(op.get_bind(), checkfirst=True)
    # The 'chat_background' media_category value stays: Postgres can't drop an enum value.
