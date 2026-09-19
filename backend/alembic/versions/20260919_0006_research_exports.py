"""Create cohort-scoped durable research exports.

Revision ID: 20260919_0006
Revises: 20260919_0005
Create Date: 2026-09-19
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "20260919_0006"
down_revision: str | None = "20260919_0005"
branch_labels: Sequence[str] | None = None
depends_on: Sequence[str] | None = None

job_status = sa.Enum(
    "queued",
    "running",
    "succeeded",
    "failed",
    "cancelled",
    name="job_status",
    native_enum=False,
    create_constraint=True,
    length=20,
)
export_resolution = sa.Enum(
    "daily",
    "detail",
    name="export_resolution",
    native_enum=False,
    create_constraint=True,
    length=20,
)


def upgrade() -> None:
    op.create_table(
        "export_jobs",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("study_id", sa.Uuid(), nullable=False),
        sa.Column("requested_by_user_id", sa.Uuid(), nullable=False),
        sa.Column("requested_start_date", sa.Date(), nullable=False),
        sa.Column("requested_end_date", sa.Date(), nullable=False),
        sa.Column("measures", sa.JSON(), server_default=sa.text("'[]'::json"), nullable=False),
        sa.Column("resolution", export_resolution, nullable=False),
        sa.Column("participant_count", sa.Integer(), nullable=False),
        sa.Column("status", job_status, server_default=sa.text("'queued'"), nullable=False),
        sa.Column("attempt_count", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("max_attempts", sa.Integer(), server_default=sa.text("3"), nullable=False),
        sa.Column(
            "next_run_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("lease_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("claim_token", sa.String(length=128), nullable=True),
        sa.Column("claimed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_heartbeat_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("failure_code", sa.String(length=100), nullable=True),
        sa.Column("failure_detail", sa.String(length=500), nullable=True),
        sa.Column("snapshot_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("artifact_relative_path", sa.String(length=1024), nullable=True),
        sa.Column("artifact_digest", sa.String(length=64), nullable=True),
        sa.Column("artifact_size_bytes", sa.BigInteger(), nullable=True),
        sa.Column("warnings", sa.JSON(), server_default=sa.text("'[]'::json"), nullable=False),
        sa.Column("result_counts", sa.JSON(), server_default=sa.text("'{}'::json"), nullable=False),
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
            "participant_count > 0",
            name="ck_export_jobs_positive_participant_count",
        ),
        sa.CheckConstraint(
            "requested_end_date >= requested_start_date",
            name="ck_export_jobs_date_order",
        ),
        sa.CheckConstraint("attempt_count >= 0", name="ck_export_jobs_nonnegative_attempts"),
        sa.CheckConstraint("max_attempts > 0", name="ck_export_jobs_positive_max_attempts"),
        sa.CheckConstraint(
            "(status = 'running' AND claim_token IS NOT NULL AND lease_expires_at IS NOT NULL) OR "
            "(status <> 'running' AND claim_token IS NULL)",
            name="ck_export_jobs_lease_state",
        ),
        sa.CheckConstraint(
            "(artifact_relative_path IS NULL AND artifact_digest IS NULL "
            "AND artifact_size_bytes IS NULL) OR (artifact_relative_path IS NOT NULL "
            "AND artifact_digest IS NOT NULL "
            "AND artifact_size_bytes IS NOT NULL)",
            name="ck_export_jobs_artifact_state",
        ),
        sa.CheckConstraint(
            "artifact_relative_path IS NULL OR artifact_relative_path NOT LIKE '/%'",
            name="ck_export_jobs_artifact_relative_path",
        ),
        sa.ForeignKeyConstraint(["requested_by_user_id"], ["users.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["study_id"], ["studies.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("claim_token"),
    )
    op.create_index("ix_export_jobs_claim", "export_jobs", ["status", "next_run_at", "created_at"])
    op.create_index(
        "ix_export_jobs_requester",
        "export_jobs",
        ["requested_by_user_id", "created_at"],
    )
    op.create_table(
        "export_participants",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("export_job_id", sa.Uuid(), nullable=False),
        sa.Column("participant_id", sa.Uuid(), nullable=False),
        sa.Column("participant_code", sa.String(length=48), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["export_job_id"], ["export_jobs.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["participant_id"], ["participants.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("export_job_id", "participant_id", name="uq_export_participants_scope"),
    )
    op.create_index(
        "ix_export_participants_job",
        "export_participants",
        ["export_job_id", "participant_code"],
    )
    op.create_table(
        "export_attempts",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("export_job_id", sa.Uuid(), nullable=False),
        sa.Column("attempt_number", sa.Integer(), nullable=False),
        sa.Column("claim_token", sa.String(length=128), nullable=False),
        sa.Column(
            "started_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("ended_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("outcome", sa.String(length=30), nullable=True),
        sa.Column("failure_code", sa.String(length=100), nullable=True),
        sa.Column("checkpoint", sa.JSON(), server_default=sa.text("'{}'::json"), nullable=False),
        sa.ForeignKeyConstraint(["export_job_id"], ["export_jobs.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "export_job_id",
            "attempt_number",
            name="uq_export_attempts_job_number",
        ),
    )
    op.create_table(
        "export_input_revisions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("export_job_id", sa.Uuid(), nullable=False),
        sa.Column("participant_id", sa.Uuid(), nullable=False),
        sa.Column("input_kind", sa.String(length=40), nullable=False),
        sa.Column("metric", sa.String(length=30), nullable=True),
        sa.Column("local_date", sa.Date(), nullable=True),
        sa.Column("immutable_id", sa.Uuid(), nullable=False),
        sa.Column("input_digest", sa.String(length=64), nullable=False),
        sa.Column("input_provenance", sa.String(length=30), nullable=False),
        sa.Column("synthetic_status", sa.String(length=20), nullable=False),
        sa.Column("row_count", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("row_count >= 0", name="ck_export_input_revisions_nonnegative_rows"),
        sa.CheckConstraint(
            "synthetic_status IN ('synthetic', 'non_synthetic', 'mixed')",
            name="ck_export_input_revisions_synthetic_status",
        ),
        sa.ForeignKeyConstraint(["export_job_id"], ["export_jobs.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["participant_id"], ["participants.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "export_job_id",
            "participant_id",
            "input_kind",
            "immutable_id",
            name="uq_export_input_revisions_scope",
        ),
    )
    op.create_index(
        "ix_export_input_revisions_job",
        "export_input_revisions",
        ["export_job_id", "input_kind", "participant_id"],
    )


def downgrade() -> None:
    op.drop_index("ix_export_input_revisions_job", table_name="export_input_revisions")
    op.drop_table("export_input_revisions")
    op.drop_table("export_attempts")
    op.drop_index("ix_export_participants_job", table_name="export_participants")
    op.drop_table("export_participants")
    op.drop_index("ix_export_jobs_requester", table_name="export_jobs")
    op.drop_index("ix_export_jobs_claim", table_name="export_jobs")
    op.drop_table("export_jobs")
