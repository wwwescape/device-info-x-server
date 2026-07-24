"""add reply_to_media_group_id column to messages

Marks a reply as quoting a whole photo/video album rather than the single message in
reply_to_id. Null for every existing row, which keeps reading as an ordinary reply.

Revision ID: 0045
Revises: 0044
Create Date: 2026-12-28

"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0045"
down_revision: str | None = "0044"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("messages", sa.Column("reply_to_media_group_id", postgresql.UUID(as_uuid=True), nullable=True))


def downgrade() -> None:
    op.drop_column("messages", "reply_to_media_group_id")
