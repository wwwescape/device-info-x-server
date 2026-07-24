"""add update_notes column to app_release

Short points about what's in the latest build, shown in the app's update popup.

Revision ID: 0046
Revises: 0045
Create Date: 2026-12-28

"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0046"
down_revision: str | None = "0045"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("app_release", sa.Column("update_notes", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("app_release", "update_notes")
