"""Preserve current source candidates outside canonical display partitions.

Revision ID: 20260919_0004
Revises: 20260919_0003
Create Date: 2026-09-19
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "20260919_0004"
down_revision: str | None = "20260919_0003"
branch_labels: Sequence[str] | None = None
depends_on: Sequence[str] | None = None


partition_metric = sa.Enum(
    "steps",
    "heart_rate",
    name="partition_metric",
    native_enum=False,
    create_constraint=True,
    length=20,
)
provenance_kind = sa.Enum(
    "upload",
    "mock",
    "google_health",
    "mixed",
    "demo_summary",
    name="provenance_kind",
    native_enum=False,
    create_constraint=True,
    length=20,
)


def upgrade() -> None:
    op.create_table(
        "source_observation_snapshots",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("participant_id", sa.Uuid(), nullable=False),
        sa.Column("metric", partition_metric, nullable=False),
        sa.Column("relative_path", sa.String(length=1024), nullable=False),
        sa.Column("content_digest", sa.String(length=64), nullable=False),
        sa.Column("row_count", sa.Integer(), nullable=False),
        sa.Column("provenance", provenance_kind, nullable=False),
        sa.Column("raw_contribution_id", sa.Uuid(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("row_count > 0", name="ck_source_observation_snapshots_positive_rows"),
        sa.CheckConstraint(
            "relative_path NOT LIKE '/%'", name="ck_source_observation_snapshots_relative_path"
        ),
        sa.ForeignKeyConstraint(["participant_id"], ["participants.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(
            ["raw_contribution_id"], ["raw_contributions.id"], ondelete="SET NULL"
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_source_observation_snapshots_lookup",
        "source_observation_snapshots",
        ["participant_id", "metric", "created_at"],
    )

    op.add_column(
        "current_observation_identities", sa.Column("source_snapshot_id", sa.Uuid(), nullable=True)
    )
    op.add_column(
        "current_observation_identities", sa.Column("source_row_index", sa.Integer(), nullable=True)
    )
    op.add_column(
        "current_observation_identities",
        sa.Column("start_time_utc", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "current_observation_identities",
        sa.Column("end_time_utc", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "current_observation_identities",
        sa.Column("sample_time_utc", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_foreign_key(
        "fk_current_observation_identities_snapshot",
        "current_observation_identities",
        "source_observation_snapshots",
        ["source_snapshot_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_check_constraint(
        "ck_current_observation_identities_snapshot_row_index",
        "current_observation_identities",
        "source_row_index IS NULL OR source_row_index >= 0",
    )
    op.create_index(
        "ix_current_observation_identities_date",
        "current_observation_identities",
        ["participant_id", "metric", "local_date"],
    )
    op.create_index(
        "ix_current_observation_identities_interval",
        "current_observation_identities",
        ["participant_id", "metric", "start_time_utc", "end_time_utc"],
    )
    op.create_index(
        "ix_current_observation_identities_sample",
        "current_observation_identities",
        ["participant_id", "metric", "sample_time_utc"],
    )
    op.create_index(
        "ix_sleep_sessions_interval",
        "sleep_session_revisions",
        ["participant_id", "start_time_utc", "end_time_utc"],
    )


def downgrade() -> None:
    op.drop_index("ix_sleep_sessions_interval", table_name="sleep_session_revisions")
    op.drop_index(
        "ix_current_observation_identities_sample", table_name="current_observation_identities"
    )
    op.drop_index(
        "ix_current_observation_identities_interval", table_name="current_observation_identities"
    )
    op.drop_index(
        "ix_current_observation_identities_date", table_name="current_observation_identities"
    )
    op.drop_constraint(
        "ck_current_observation_identities_snapshot_row_index",
        "current_observation_identities",
        type_="check",
    )
    op.drop_constraint(
        "fk_current_observation_identities_snapshot",
        "current_observation_identities",
        type_="foreignkey",
    )
    op.drop_column("current_observation_identities", "sample_time_utc")
    op.drop_column("current_observation_identities", "end_time_utc")
    op.drop_column("current_observation_identities", "start_time_utc")
    op.drop_column("current_observation_identities", "source_row_index")
    op.drop_column("current_observation_identities", "source_snapshot_id")
    op.drop_index(
        "ix_source_observation_snapshots_lookup", table_name="source_observation_snapshots"
    )
    op.drop_table("source_observation_snapshots")
