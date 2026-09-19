"""Capture export source digests and classify existing synthetic uploads.

Revision ID: 20260919_0008
Revises: 20260919_0007
Create Date: 2026-09-19
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "20260919_0008"
down_revision: str | None = "20260919_0007"
branch_labels: Sequence[str] | None = None
depends_on: Sequence[str] | None = None


def upgrade() -> None:
    # Every pre-0008 raw contribution was accepted only through the documented
    # synthetic archive or mock path. New writers must assign this explicitly.
    op.add_column("raw_contributions", sa.Column("is_synthetic", sa.Boolean(), nullable=True))
    op.execute("UPDATE raw_contributions SET is_synthetic = true")

    # Existing completed artifacts are immutable. This database field preserves
    # source identity for snapshots captured after this migration without paths,
    # labels, account identities, or source logical keys.
    op.add_column(
        "export_input_revisions",
        sa.Column("source_lineage", sa.JSON(), nullable=True),
    )
    op.execute("UPDATE export_input_revisions SET source_lineage = '[]'::json")
    op.alter_column("export_input_revisions", "source_lineage", nullable=False)


def downgrade() -> None:
    op.drop_column("export_input_revisions", "source_lineage")
    op.drop_column("raw_contributions", "is_synthetic")
