"""Real consent, encrypted Google grants and session-bound OAuth attempts."""

import sqlalchemy as sa

from alembic import op

revision = "20261004_0009"
down_revision = "20260919_0008"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("studies", sa.Column("consent_version", sa.String(100)))
    op.add_column("studies", sa.Column("consent_text", sa.Text()))
    op.add_column("consent_records", sa.Column("document_text", sa.Text()))
    op.add_column("source_connections", sa.Column("generation", sa.Uuid(), nullable=True))
    op.execute("UPDATE source_connections SET generation = gen_random_uuid()")
    op.alter_column("source_connections", "generation", nullable=False)
    op.add_column("source_connections", sa.Column("google_identity_hash", sa.String(64)))
    op.create_unique_constraint(
        "uq_source_google_identity", "source_connections", ["google_identity_hash"]
    )
    op.create_table(
        "google_grants",
        sa.Column(
            "source_id",
            sa.Uuid(),
            sa.ForeignKey("source_connections.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("encrypted_refresh_token", sa.Text(), nullable=False),
        sa.Column("client_id", sa.String(240), nullable=False),
        sa.Column("scopes", sa.JSON(), nullable=False),
        sa.Column("history_start", sa.Date(), nullable=False),
        sa.Column("history_next", sa.Date(), nullable=False),
        sa.Column("backfill_complete", sa.Boolean(), nullable=False),
    )
    op.create_table(
        "google_oauth_attempts",
        sa.Column("state_hash", sa.String(64), primary_key=True),
        sa.Column(
            "session_id",
            sa.Uuid(),
            sa.ForeignKey("sessions.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "source_id",
            sa.Uuid(),
            sa.ForeignKey("source_connections.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("generation", sa.Uuid(), nullable=False),
        sa.Column("encrypted_verifier", sa.Text(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_google_oauth_attempts_source_id", "google_oauth_attempts", ["source_id"])


def downgrade():
    op.drop_table("google_oauth_attempts")
    op.drop_table("google_grants")
    op.drop_constraint("uq_source_google_identity", "source_connections")
    op.drop_column("source_connections", "google_identity_hash")
    op.drop_column("source_connections", "generation")
    op.drop_column("consent_records", "document_text")
    op.drop_column("studies", "consent_text")
    op.drop_column("studies", "consent_version")
