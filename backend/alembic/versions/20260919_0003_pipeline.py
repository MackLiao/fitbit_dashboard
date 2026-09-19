"""Create durable ingestion, private dataset, and provider-boundary metadata.

Revision ID: 20260919_0003
Revises: 20260919_0002
Create Date: 2026-09-19
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "20260919_0003"
down_revision: str | None = "20260919_0002"
branch_labels: Sequence[str] | None = None
depends_on: Sequence[str] | None = None

contribution_kind = sa.Enum(
    "upload",
    "source_sync",
    name="contribution_kind",
    native_enum=False,
    create_constraint=True,
    length=20,
)
source_provider = sa.Enum(
    "mock",
    "google_health",
    name="source_provider",
    native_enum=False,
    create_constraint=True,
    length=20,
)
source_connection_status = sa.Enum(
    "active",
    "disconnected",
    "error",
    name="source_connection_status",
    native_enum=False,
    create_constraint=True,
    length=20,
)
job_kind = sa.Enum(
    "import_archive",
    "sync_source",
    name="job_kind",
    native_enum=False,
    create_constraint=True,
    length=20,
)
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
metric_name = sa.Enum(
    "steps",
    "heart_rate",
    "sleep",
    name="metric_name",
    native_enum=False,
    create_constraint=True,
    length=20,
)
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
sleep_type = sa.Enum(
    "classic", "stages", name="sleep_type", native_enum=False, create_constraint=True, length=20
)
sleep_stages_status = sa.Enum(
    "available",
    "pending",
    "unavailable",
    name="sleep_stages_status",
    native_enum=False,
    create_constraint=True,
    length=20,
)


def upgrade() -> None:
    op.create_table(
        "source_connections",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("participant_id", sa.Uuid(), nullable=False),
        sa.Column("provider", source_provider, nullable=False),
        sa.Column(
            "status", source_connection_status, server_default=sa.text("'active'"), nullable=False
        ),
        sa.Column("private_reference", sa.String(length=512), nullable=True),
        sa.Column(
            "private_config", sa.JSON(), server_default=sa.text("'{}'::json"), nullable=False
        ),
        sa.Column("next_sync_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_synced_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error_code", sa.String(length=100), nullable=True),
        sa.Column("disconnected_at", sa.DateTime(timezone=True), nullable=True),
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
        sa.ForeignKeyConstraint(["participant_id"], ["participants.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "participant_id", "provider", name="uq_source_connections_participant_provider"
        ),
    )
    op.create_index("ix_source_connections_due", "source_connections", ["status", "next_sync_at"])
    op.create_table(
        "raw_contributions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("participant_id", sa.Uuid(), nullable=False),
        sa.Column("source_connection_id", sa.Uuid(), nullable=True),
        sa.Column("kind", contribution_kind, nullable=False),
        sa.Column("content_digest", sa.String(length=64), nullable=False),
        sa.Column("relative_path", sa.String(length=1024), nullable=False),
        sa.Column("source_label", sa.String(length=240), nullable=False),
        sa.Column("parser_version", sa.String(length=100), nullable=False),
        sa.Column("record_count", sa.Integer(), nullable=True),
        sa.Column("received_by_user_id", sa.Uuid(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "relative_path NOT LIKE '/%'", name="ck_raw_contributions_relative_path"
        ),
        sa.ForeignKeyConstraint(["participant_id"], ["participants.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["received_by_user_id"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(
            ["source_connection_id"], ["source_connections.id"], ondelete="SET NULL"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "participant_id",
            "content_digest",
            "kind",
            name="uq_raw_contributions_participant_digest_kind",
        ),
    )
    op.create_table(
        "ingestion_jobs",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("participant_id", sa.Uuid(), nullable=False),
        sa.Column("raw_contribution_id", sa.Uuid(), nullable=True),
        sa.Column("source_connection_id", sa.Uuid(), nullable=True),
        sa.Column("kind", job_kind, nullable=False),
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
        sa.Column("result_counts", sa.JSON(), server_default=sa.text("'{}'::json"), nullable=False),
        sa.Column("requested_by_user_id", sa.Uuid(), nullable=True),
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
        sa.CheckConstraint("attempt_count >= 0", name="ck_ingestion_jobs_nonnegative_attempts"),
        sa.CheckConstraint("max_attempts > 0", name="ck_ingestion_jobs_positive_max_attempts"),
        sa.CheckConstraint(
            "(status = 'running' AND claim_token IS NOT NULL AND lease_expires_at IS NOT NULL) OR "
            "(status <> 'running' AND claim_token IS NULL)",
            name="ck_ingestion_jobs_lease_state",
        ),
        sa.ForeignKeyConstraint(["participant_id"], ["participants.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(
            ["raw_contribution_id"], ["raw_contributions.id"], ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(["requested_by_user_id"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(
            ["source_connection_id"], ["source_connections.id"], ondelete="SET NULL"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("claim_token"),
    )
    op.create_index(
        "ix_ingestion_jobs_claim", "ingestion_jobs", ["status", "next_run_at", "created_at"]
    )
    op.create_table(
        "job_attempts",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("job_id", sa.Uuid(), nullable=False),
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
        sa.ForeignKeyConstraint(["job_id"], ["ingestion_jobs.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("job_id", "attempt_number", name="uq_job_attempts_job_number"),
    )
    op.create_table(
        "dataset_partitions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("participant_id", sa.Uuid(), nullable=False),
        sa.Column("metric", partition_metric, nullable=False),
        sa.Column("local_date", sa.Date(), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("relative_path", sa.String(length=1024), nullable=False),
        sa.Column("content_digest", sa.String(length=64), nullable=False),
        sa.Column("row_count", sa.Integer(), nullable=False),
        sa.Column("conflict_count", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("provenance", provenance_kind, nullable=False),
        sa.Column("input_lineage", sa.JSON(), server_default=sa.text("'[]'::json"), nullable=False),
        sa.Column("raw_contribution_id", sa.Uuid(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("row_count > 0", name="ck_dataset_partitions_positive_rows"),
        sa.CheckConstraint(
            "conflict_count >= 0", name="ck_dataset_partitions_nonnegative_conflicts"
        ),
        sa.CheckConstraint(
            "relative_path NOT LIKE '/%'", name="ck_dataset_partitions_relative_path"
        ),
        sa.ForeignKeyConstraint(["participant_id"], ["participants.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(
            ["raw_contribution_id"], ["raw_contributions.id"], ondelete="SET NULL"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "participant_id",
            "metric",
            "local_date",
            "revision",
            name="uq_dataset_partitions_revision",
        ),
    )
    op.create_index(
        "ix_dataset_partitions_lookup",
        "dataset_partitions",
        ["participant_id", "metric", "local_date"],
    )
    op.create_table(
        "current_dataset_partitions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("participant_id", sa.Uuid(), nullable=False),
        sa.Column("metric", partition_metric, nullable=False),
        sa.Column("local_date", sa.Date(), nullable=False),
        sa.Column("partition_id", sa.Uuid(), nullable=False),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["participant_id"], ["participants.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["partition_id"], ["dataset_partitions.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("partition_id", name="uq_current_dataset_partitions_partition"),
        sa.UniqueConstraint(
            "participant_id", "metric", "local_date", name="uq_current_dataset_partitions_scope"
        ),
    )
    op.create_table(
        "current_observation_identities",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("participant_id", sa.Uuid(), nullable=False),
        sa.Column("metric", partition_metric, nullable=False),
        sa.Column("source_origin", sa.String(length=240), nullable=False),
        sa.Column("source_key", sa.String(length=512), nullable=False),
        sa.Column("source_revision", sa.BigInteger(), nullable=False),
        sa.Column("semantic_digest", sa.String(length=64), nullable=False),
        sa.Column("local_date", sa.Date(), nullable=False),
        sa.Column("partition_id", sa.Uuid(), nullable=True),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["participant_id"], ["participants.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["partition_id"], ["dataset_partitions.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "participant_id",
            "metric",
            "source_origin",
            "source_key",
            name="uq_current_observation_identities_source_key",
        ),
    )
    op.create_index(
        "ix_current_observation_identities_partition",
        "current_observation_identities",
        ["partition_id"],
    )
    op.create_table(
        "daily_summary_revisions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("participant_id", sa.Uuid(), nullable=False),
        sa.Column("metric", metric_name, nullable=False),
        sa.Column("local_date", sa.Date(), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("value_integer", sa.BigInteger(), nullable=True),
        sa.Column("value_decimal", sa.Numeric(precision=24, scale=4), nullable=True),
        sa.Column("observed_count", sa.Integer(), nullable=True),
        sa.Column("raw_observation_count", sa.Integer(), nullable=True),
        sa.Column("conflict_count", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("provenance", provenance_kind, nullable=False),
        sa.Column("input_lineage", sa.JSON(), server_default=sa.text("'[]'::json"), nullable=False),
        sa.Column("partition_id", sa.Uuid(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "observed_count IS NULL OR observed_count >= 0", name="ck_daily_summary_observed"
        ),
        sa.CheckConstraint(
            "raw_observation_count IS NULL OR raw_observation_count >= 0",
            name="ck_daily_summary_raw_observed",
        ),
        sa.CheckConstraint(
            "provenance <> 'demo_summary' OR "
            "(partition_id IS NULL AND raw_observation_count IS NULL)",
            name="ck_daily_summary_demo_no_raw",
        ),
        sa.ForeignKeyConstraint(["participant_id"], ["participants.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["partition_id"], ["dataset_partitions.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "participant_id", "metric", "local_date", "revision", name="uq_daily_summary_revisions"
        ),
    )
    op.create_index(
        "ix_daily_summary_lookup",
        "daily_summary_revisions",
        ["participant_id", "metric", "local_date"],
    )
    op.create_table(
        "current_daily_summaries",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("participant_id", sa.Uuid(), nullable=False),
        sa.Column("metric", metric_name, nullable=False),
        sa.Column("local_date", sa.Date(), nullable=False),
        sa.Column("summary_revision_id", sa.Uuid(), nullable=False),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["participant_id"], ["participants.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(
            ["summary_revision_id"], ["daily_summary_revisions.id"], ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("summary_revision_id", name="uq_current_daily_summaries_revision"),
        sa.UniqueConstraint(
            "participant_id", "metric", "local_date", name="uq_current_daily_summaries_scope"
        ),
    )
    op.create_table(
        "sleep_session_revisions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("participant_id", sa.Uuid(), nullable=False),
        sa.Column("source_origin", sa.String(length=240), nullable=False),
        sa.Column("source_key", sa.String(length=512), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("source_revision", sa.BigInteger(), nullable=False),
        sa.Column("semantic_digest", sa.String(length=64), nullable=False),
        sa.Column("start_time_utc", sa.DateTime(timezone=True), nullable=False),
        sa.Column("end_time_utc", sa.DateTime(timezone=True), nullable=False),
        sa.Column("start_offset_seconds", sa.Integer(), nullable=False),
        sa.Column("end_offset_seconds", sa.Integer(), nullable=False),
        sa.Column("end_local_date", sa.Date(), nullable=False),
        sa.Column("sleep_type", sleep_type, nullable=False),
        sa.Column("processed", sa.Boolean(), nullable=False),
        sa.Column("stages_status", sleep_stages_status, nullable=False),
        sa.Column("summary", sa.JSON(), nullable=True),
        sa.Column("provenance", provenance_kind, nullable=False),
        sa.Column("raw_contribution_id", sa.Uuid(), nullable=True),
        sa.Column("quality_flags", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "end_time_utc > start_time_utc", name="ck_sleep_session_positive_duration"
        ),
        sa.ForeignKeyConstraint(["participant_id"], ["participants.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(
            ["raw_contribution_id"], ["raw_contributions.id"], ondelete="SET NULL"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "participant_id",
            "source_origin",
            "source_key",
            "revision",
            name="uq_sleep_session_revisions_version",
        ),
    )
    op.create_index(
        "ix_sleep_sessions_end_date",
        "sleep_session_revisions",
        ["participant_id", "end_local_date"],
    )
    op.create_table(
        "sleep_stage_revisions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("session_revision_id", sa.Uuid(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("start_time_utc", sa.DateTime(timezone=True), nullable=False),
        sa.Column("end_time_utc", sa.DateTime(timezone=True), nullable=False),
        sa.Column("start_offset_seconds", sa.Integer(), nullable=False),
        sa.Column("end_offset_seconds", sa.Integer(), nullable=False),
        sa.Column("stage_type", sa.String(length=30), nullable=False),
        sa.CheckConstraint(
            "end_time_utc > start_time_utc", name="ck_sleep_stage_positive_duration"
        ),
        sa.ForeignKeyConstraint(
            ["session_revision_id"], ["sleep_session_revisions.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "session_revision_id", "position", name="uq_sleep_stage_revision_position"
        ),
    )
    op.create_table(
        "current_sleep_sessions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("participant_id", sa.Uuid(), nullable=False),
        sa.Column("source_origin", sa.String(length=240), nullable=False),
        sa.Column("source_key", sa.String(length=512), nullable=False),
        sa.Column("session_revision_id", sa.Uuid(), nullable=False),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["participant_id"], ["participants.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(
            ["session_revision_id"], ["sleep_session_revisions.id"], ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("session_revision_id", name="uq_current_sleep_sessions_revision"),
        sa.UniqueConstraint(
            "participant_id",
            "source_origin",
            "source_key",
            name="uq_current_sleep_sessions_source_key",
        ),
    )


def downgrade() -> None:
    op.drop_table("current_sleep_sessions")
    op.drop_table("sleep_stage_revisions")
    op.drop_index("ix_sleep_sessions_end_date", table_name="sleep_session_revisions")
    op.drop_table("sleep_session_revisions")
    op.drop_table("current_daily_summaries")
    op.drop_index("ix_daily_summary_lookup", table_name="daily_summary_revisions")
    op.drop_table("daily_summary_revisions")
    op.drop_index(
        "ix_current_observation_identities_partition", table_name="current_observation_identities"
    )
    op.drop_table("current_observation_identities")
    op.drop_table("current_dataset_partitions")
    op.drop_index("ix_dataset_partitions_lookup", table_name="dataset_partitions")
    op.drop_table("dataset_partitions")
    op.drop_table("job_attempts")
    op.drop_index("ix_ingestion_jobs_claim", table_name="ingestion_jobs")
    op.drop_table("ingestion_jobs")
    op.drop_table("raw_contributions")
    op.drop_index("ix_source_connections_due", table_name="source_connections")
    op.drop_table("source_connections")
