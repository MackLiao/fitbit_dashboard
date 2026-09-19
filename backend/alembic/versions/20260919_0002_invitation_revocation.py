"""Add invitation revocation state.

Revision ID: 20260919_0002
Revises: 20260919_0001
Create Date: 2026-09-19
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "20260919_0002"
down_revision: str | None = "20260919_0001"
branch_labels: Sequence[str] | None = None
depends_on: Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("invitations", sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True))
    op.create_check_constraint(
        "ck_invitations_not_accepted_and_revoked",
        "invitations",
        "NOT (accepted_at IS NOT NULL AND revoked_at IS NOT NULL)",
    )


def downgrade() -> None:
    op.drop_constraint("ck_invitations_not_accepted_and_revoked", "invitations", type_="check")
    op.drop_column("invitations", "revoked_at")
