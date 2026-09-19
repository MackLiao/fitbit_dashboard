"""Persist deterministic demo-seed completion without recreating withdrawn history.

Revision ID: 20260919_0007
Revises: 20260919_0006
Create Date: 2026-09-19
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "20260919_0007"
down_revision: str | None = "20260919_0006"
branch_labels: Sequence[str] | None = None
depends_on: Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "demo_seed_markers",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("participant_id", sa.Uuid(), nullable=False),
        sa.Column("seed_version", sa.String(length=50), nullable=False),
        sa.Column("anchor_end_date", sa.Date(), nullable=False),
        sa.Column("daily_seed_state", sa.String(length=30), nullable=False),
        sa.Column(
            "raw_seed_state",
            sa.String(length=30),
            server_default=sa.text("'pending'"),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "daily_seed_state IN ('seeded', 'preserved_existing_data')",
            name="ck_demo_seed_markers_daily_state",
        ),
        sa.CheckConstraint(
            "raw_seed_state IN ('pending', 'seeded', 'preserved_existing_data', "
            "'skipped_ineligible')",
            name="ck_demo_seed_markers_raw_state",
        ),
        sa.ForeignKeyConstraint(["participant_id"], ["participants.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "participant_id",
            "seed_version",
            name="uq_demo_seed_markers_participant_version",
        ),
    )
    op.create_index(
        "ix_demo_seed_markers_version",
        "demo_seed_markers",
        ["seed_version", "participant_id"],
    )


def downgrade() -> None:
    op.drop_index("ix_demo_seed_markers_version", table_name="demo_seed_markers")
    op.drop_table("demo_seed_markers")
