"""Relational foundation for accounts, study authorization, and consent."""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    Enum,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base


def utcnow() -> datetime:
    return datetime.now(UTC)


class MembershipRole(StrEnum):
    ADMIN = "admin"
    RESEARCHER = "researcher"
    PATIENT = "patient"


class EnrollmentStatus(StrEnum):
    PENDING_CONSENT = "pending_consent"
    ACTIVE = "active"
    WITHDRAWN = "withdrawn"


class ConsentStatus(StrEnum):
    GRANTED = "granted"
    WITHDRAWN = "withdrawn"


class ContributionKind(StrEnum):
    UPLOAD = "upload"
    SOURCE_SYNC = "source_sync"


class SourceProvider(StrEnum):
    MOCK = "mock"
    GOOGLE_HEALTH = "google_health"


class SourceConnectionStatus(StrEnum):
    ACTIVE = "active"
    DISCONNECTED = "disconnected"
    ERROR = "error"


class JobKind(StrEnum):
    IMPORT_ARCHIVE = "import_archive"
    SYNC_SOURCE = "sync_source"


class JobStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"


class ExportResolution(StrEnum):
    DAILY = "daily"
    DETAIL = "detail"


class MetricName(StrEnum):
    STEPS = "steps"
    HEART_RATE = "heart_rate"
    SLEEP = "sleep"


class PartitionMetric(StrEnum):
    STEPS = "steps"
    HEART_RATE = "heart_rate"


class ProvenanceKind(StrEnum):
    UPLOAD = "upload"
    MOCK = "mock"
    GOOGLE_HEALTH = "google_health"
    MIXED = "mixed"
    DEMO_SUMMARY = "demo_summary"


class SleepType(StrEnum):
    CLASSIC = "classic"
    STAGES = "stages"


class SleepStagesStatus(StrEnum):
    AVAILABLE = "available"
    PENDING = "pending"
    UNAVAILABLE = "unavailable"


membership_role_enum = Enum(
    MembershipRole,
    name="membership_role",
    native_enum=False,
    create_constraint=True,
    length=20,
    values_callable=lambda enum_type: [member.value for member in enum_type],
)
enrollment_status_enum = Enum(
    EnrollmentStatus,
    name="enrollment_status",
    native_enum=False,
    create_constraint=True,
    length=20,
    values_callable=lambda enum_type: [member.value for member in enum_type],
)
consent_status_enum = Enum(
    ConsentStatus,
    name="consent_status",
    native_enum=False,
    create_constraint=True,
    length=20,
    values_callable=lambda enum_type: [member.value for member in enum_type],
)
contribution_kind_enum = Enum(
    ContributionKind,
    name="contribution_kind",
    native_enum=False,
    create_constraint=True,
    length=20,
    values_callable=lambda enum_type: [member.value for member in enum_type],
)
source_provider_enum = Enum(
    SourceProvider,
    name="source_provider",
    native_enum=False,
    create_constraint=True,
    length=20,
    values_callable=lambda enum_type: [member.value for member in enum_type],
)
source_connection_status_enum = Enum(
    SourceConnectionStatus,
    name="source_connection_status",
    native_enum=False,
    create_constraint=True,
    length=20,
    values_callable=lambda enum_type: [member.value for member in enum_type],
)
job_kind_enum = Enum(
    JobKind,
    name="job_kind",
    native_enum=False,
    create_constraint=True,
    length=20,
    values_callable=lambda enum_type: [member.value for member in enum_type],
)
job_status_enum = Enum(
    JobStatus,
    name="job_status",
    native_enum=False,
    create_constraint=True,
    length=20,
    values_callable=lambda enum_type: [member.value for member in enum_type],
)
export_resolution_enum = Enum(
    ExportResolution,
    name="export_resolution",
    native_enum=False,
    create_constraint=True,
    length=20,
    values_callable=lambda enum_type: [member.value for member in enum_type],
)
metric_name_enum = Enum(
    MetricName,
    name="metric_name",
    native_enum=False,
    create_constraint=True,
    length=20,
    values_callable=lambda enum_type: [member.value for member in enum_type],
)
partition_metric_enum = Enum(
    PartitionMetric,
    name="partition_metric",
    native_enum=False,
    create_constraint=True,
    length=20,
    values_callable=lambda enum_type: [member.value for member in enum_type],
)
provenance_kind_enum = Enum(
    ProvenanceKind,
    name="provenance_kind",
    native_enum=False,
    create_constraint=True,
    length=20,
    values_callable=lambda enum_type: [member.value for member in enum_type],
)
sleep_type_enum = Enum(
    SleepType,
    name="sleep_type",
    native_enum=False,
    create_constraint=True,
    length=20,
    values_callable=lambda enum_type: [member.value for member in enum_type],
)
sleep_stages_status_enum = Enum(
    SleepStagesStatus,
    name="sleep_stages_status",
    native_enum=False,
    create_constraint=True,
    length=20,
    values_callable=lambda enum_type: [member.value for member in enum_type],
)


class User(Base):
    __tablename__ = "users"
    __table_args__ = (CheckConstraint("email = lower(email)", name="ck_users_email_lowercase"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    email: Mapped[str] = mapped_column(String(320), unique=True, nullable=False)
    password_hash: Mapped[str] = mapped_column(String(512), nullable=False)
    is_active: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=text("true")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utcnow,
        onupdate=utcnow,
        server_default=func.now(),
    )

    sessions: Mapped[list[Session]] = relationship(back_populates="user")
    memberships: Mapped[list[Membership]] = relationship(back_populates="user")
    participant: Mapped[Participant | None] = relationship(back_populates="user", uselist=False)


class Session(Base):
    __tablename__ = "sessions"
    __table_args__ = (
        CheckConstraint("expires_at > created_at", name="ck_sessions_expiry_after_creation"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    csrf_token_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    invalidated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, server_default=func.now()
    )

    user: Mapped[User] = relationship(back_populates="sessions")


class Study(Base):
    __tablename__ = "studies"

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    consent_version: Mapped[str | None] = mapped_column(String(100))
    consent_text: Mapped[str | None] = mapped_column(Text)
    code: Mapped[str] = mapped_column(String(48), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(240), nullable=False)
    is_active: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=text("true")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utcnow,
        onupdate=utcnow,
        server_default=func.now(),
    )

    memberships: Mapped[list[Membership]] = relationship(back_populates="study")
    enrollments: Mapped[list[Enrollment]] = relationship(back_populates="study")
    invitations: Mapped[list[Invitation]] = relationship(back_populates="study")


class Membership(Base):
    __tablename__ = "memberships"
    __table_args__ = (
        CheckConstraint(
            "(role = 'admin' AND study_id IS NULL) OR "
            "(role = 'researcher' AND study_id IS NOT NULL)",
            name="ck_memberships_role_scope",
        ),
        UniqueConstraint("user_id", "study_id", "role", name="uq_memberships_user_study_role"),
        Index(
            "uq_memberships_global_admin",
            "user_id",
            unique=True,
            postgresql_where=text("role = 'admin'"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    study_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("studies.id", ondelete="CASCADE"), nullable=True
    )
    role: Mapped[MembershipRole] = mapped_column(membership_role_enum, nullable=False)
    is_active: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=text("true")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utcnow,
        onupdate=utcnow,
        server_default=func.now(),
    )

    user: Mapped[User] = relationship(back_populates="memberships")
    study: Mapped[Study | None] = relationship(back_populates="memberships")


class Participant(Base):
    __tablename__ = "participants"

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), unique=True, nullable=False
    )
    participant_code: Mapped[str] = mapped_column(String(48), unique=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, server_default=func.now()
    )

    user: Mapped[User] = relationship(back_populates="participant")
    enrollments: Mapped[list[Enrollment]] = relationship(back_populates="participant")
    source_connections: Mapped[list[SourceConnection]] = relationship(back_populates="participant")
    raw_contributions: Mapped[list[RawContribution]] = relationship(back_populates="participant")
    jobs: Mapped[list[IngestionJob]] = relationship(back_populates="participant")
    partitions: Mapped[list[DatasetPartition]] = relationship(back_populates="participant")
    daily_summary_revisions: Mapped[list[DailySummaryRevision]] = relationship(
        back_populates="participant"
    )
    sleep_session_revisions: Mapped[list[SleepSessionRevision]] = relationship(
        back_populates="participant"
    )


class Enrollment(Base):
    __tablename__ = "enrollments"
    __table_args__ = (
        UniqueConstraint("participant_id", "study_id", name="uq_enrollments_participant_study"),
        CheckConstraint(
            "(status = 'withdrawn' AND withdrawn_at IS NOT NULL) OR "
            "(status <> 'withdrawn' AND withdrawn_at IS NULL)",
            name="ck_enrollments_withdrawal_timestamp",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    participant_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("participants.id", ondelete="RESTRICT"), nullable=False
    )
    study_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("studies.id", ondelete="RESTRICT"), nullable=False
    )
    status: Mapped[EnrollmentStatus] = mapped_column(
        enrollment_status_enum,
        nullable=False,
        default=EnrollmentStatus.PENDING_CONSENT,
        server_default=text("'pending_consent'"),
    )
    is_eligible: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=text("true")
    )
    sharing_enabled: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    enrolled_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, server_default=func.now()
    )
    withdrawn_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utcnow,
        onupdate=utcnow,
        server_default=func.now(),
    )

    participant: Mapped[Participant] = relationship(back_populates="enrollments")
    study: Mapped[Study] = relationship(back_populates="enrollments")
    consent_records: Mapped[list[ConsentRecord]] = relationship(back_populates="enrollment")


class ConsentRecord(Base):
    __tablename__ = "consent_records"
    __table_args__ = (
        UniqueConstraint(
            "enrollment_id", "revision", name="uq_consent_records_enrollment_revision"
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    enrollment_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("enrollments.id", ondelete="RESTRICT"), nullable=False
    )
    revision: Mapped[int] = mapped_column(Integer, nullable=False)
    document_version: Mapped[str] = mapped_column(String(100), nullable=False)
    document_text: Mapped[str | None] = mapped_column(Text)
    status: Mapped[ConsentStatus] = mapped_column(consent_status_enum, nullable=False)
    recorded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, server_default=func.now()
    )
    recorded_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )

    enrollment: Mapped[Enrollment] = relationship(back_populates="consent_records")

    @classmethod
    def withdrawal_for(cls, enrollment: Enrollment, *, document_version: str) -> ConsentRecord:
        next_revision = (
            max((record.revision for record in enrollment.consent_records), default=0) + 1
        )
        return cls(
            enrollment_id=enrollment.id,
            revision=next_revision,
            document_version=document_version,
            status=ConsentStatus.WITHDRAWN,
        )


class Invitation(Base):
    __tablename__ = "invitations"
    __table_args__ = (
        CheckConstraint("email = lower(email)", name="ck_invitations_email_lowercase"),
        CheckConstraint(
            "(role = 'admin' AND study_id IS NULL) OR "
            "(role IN ('researcher', 'patient') AND study_id IS NOT NULL)",
            name="ck_invitations_role_scope",
        ),
        CheckConstraint(
            "NOT (accepted_at IS NOT NULL AND revoked_at IS NOT NULL)",
            name="ck_invitations_not_accepted_and_revoked",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    email: Mapped[str] = mapped_column(String(320), nullable=False)
    role: Mapped[MembershipRole] = mapped_column(membership_role_enum, nullable=False)
    study_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("studies.id", ondelete="RESTRICT"), nullable=True
    )
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    accepted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    accepted_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    created_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, server_default=func.now()
    )

    study: Mapped[Study | None] = relationship(back_populates="invitations")


class AuditEvent(Base):
    __tablename__ = "audit_events"

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    actor_user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    study_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("studies.id", ondelete="SET NULL"), nullable=True
    )
    event_type: Mapped[str] = mapped_column(String(100), nullable=False)
    target_type: Mapped[str] = mapped_column(String(100), nullable=False)
    target_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True))
    details: Mapped[dict[str, Any]] = mapped_column(
        JSON, nullable=False, default=dict, server_default=text("'{}'")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, server_default=func.now()
    )


class SourceConnection(Base):
    """A private source binding.  API responses never expose private reference/config fields."""

    __tablename__ = "source_connections"
    __table_args__ = (
        UniqueConstraint(
            "participant_id", "provider", name="uq_source_connections_participant_provider"
        ),
        Index("ix_source_connections_due", "status", "next_sync_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    participant_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("participants.id", ondelete="RESTRICT"), nullable=False
    )
    provider: Mapped[SourceProvider] = mapped_column(source_provider_enum, nullable=False)
    status: Mapped[SourceConnectionStatus] = mapped_column(
        source_connection_status_enum,
        nullable=False,
        default=SourceConnectionStatus.ACTIVE,
        server_default=text("'active'"),
    )
    generation: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False, default=uuid.uuid4)
    google_identity_hash: Mapped[str | None] = mapped_column(String(64), unique=True)
    private_reference: Mapped[str | None] = mapped_column(String(512))
    private_config: Mapped[dict[str, Any]] = mapped_column(
        JSON, nullable=False, default=dict, server_default=text("'{}'")
    )
    next_sync_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_synced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_error_code: Mapped[str | None] = mapped_column(String(100))
    disconnected_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utcnow,
        onupdate=utcnow,
        server_default=func.now(),
    )

    participant: Mapped[Participant] = relationship(back_populates="source_connections")
    raw_contributions: Mapped[list[RawContribution]] = relationship(
        back_populates="source_connection"
    )
    jobs: Mapped[list[IngestionJob]] = relationship(back_populates="source_connection")


class GoogleGrant(Base):
    """Only ciphertext is durable. Identity reservation lives on SourceConnection."""

    __tablename__ = "google_grants"
    source_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("source_connections.id", ondelete="CASCADE"), primary_key=True
    )
    encrypted_refresh_token: Mapped[str] = mapped_column(Text, nullable=False)
    client_id: Mapped[str] = mapped_column(String(240), nullable=False)
    scopes: Mapped[list[str]] = mapped_column(JSON, nullable=False)
    history_start: Mapped[date] = mapped_column(Date, nullable=False)
    history_next: Mapped[date] = mapped_column(Date, nullable=False)
    backfill_complete: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)


class GoogleOAuthAttempt(Base):
    __tablename__ = "google_oauth_attempts"
    state_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    session_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("sessions.id", ondelete="CASCADE"), nullable=False
    )
    source_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("source_connections.id", ondelete="CASCADE"), nullable=False, index=True
    )
    generation: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    encrypted_verifier: Mapped[str] = mapped_column(Text, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class RawContribution(Base):
    """An opaque raw upload or source response held under a generated private relative path."""

    __tablename__ = "raw_contributions"
    __table_args__ = (
        UniqueConstraint(
            "participant_id",
            "content_digest",
            "kind",
            name="uq_raw_contributions_participant_digest_kind",
        ),
        CheckConstraint("relative_path NOT LIKE '/%'", name="ck_raw_contributions_relative_path"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    participant_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("participants.id", ondelete="RESTRICT"), nullable=False
    )
    source_connection_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("source_connections.id", ondelete="SET NULL")
    )
    kind: Mapped[ContributionKind] = mapped_column(contribution_kind_enum, nullable=False)
    content_digest: Mapped[str] = mapped_column(String(64), nullable=False)
    relative_path: Mapped[str] = mapped_column(String(1024), nullable=False)
    source_label: Mapped[str] = mapped_column(String(240), nullable=False)
    parser_version: Mapped[str] = mapped_column(String(100), nullable=False)
    # This is intentionally distinct from `kind`: an upload is an acquisition
    # path, while the archive content may be synthetic or eventually real. A
    # legacy queued archive can remain unclassified only until its manifest is
    # verified by the worker; it cannot be published or exported while unknown.
    is_synthetic: Mapped[bool | None] = mapped_column(Boolean)
    record_count: Mapped[int | None] = mapped_column(Integer)
    received_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, server_default=func.now()
    )

    participant: Mapped[Participant] = relationship(back_populates="raw_contributions")
    source_connection: Mapped[SourceConnection | None] = relationship(
        back_populates="raw_contributions"
    )
    jobs: Mapped[list[IngestionJob]] = relationship(back_populates="raw_contribution")


class IngestionJob(Base):
    """Durable background work with a worker-owned lease and safe receipt fields."""

    __tablename__ = "ingestion_jobs"
    __table_args__ = (
        CheckConstraint("attempt_count >= 0", name="ck_ingestion_jobs_nonnegative_attempts"),
        CheckConstraint("max_attempts > 0", name="ck_ingestion_jobs_positive_max_attempts"),
        CheckConstraint(
            "(status = 'running' AND claim_token IS NOT NULL AND lease_expires_at IS NOT NULL) OR "
            "(status <> 'running' AND claim_token IS NULL)",
            name="ck_ingestion_jobs_lease_state",
        ),
        Index("ix_ingestion_jobs_claim", "status", "next_run_at", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    participant_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("participants.id", ondelete="RESTRICT"), nullable=False
    )
    raw_contribution_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("raw_contributions.id", ondelete="RESTRICT")
    )
    source_connection_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("source_connections.id", ondelete="SET NULL")
    )
    kind: Mapped[JobKind] = mapped_column(job_kind_enum, nullable=False)
    status: Mapped[JobStatus] = mapped_column(
        job_status_enum, nullable=False, default=JobStatus.QUEUED, server_default=text("'queued'")
    )
    attempt_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    max_attempts: Mapped[int] = mapped_column(
        Integer, nullable=False, default=3, server_default=text("3")
    )
    next_run_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, server_default=func.now()
    )
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    claim_token: Mapped[str | None] = mapped_column(String(128), unique=True)
    claimed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_heartbeat_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    failure_code: Mapped[str | None] = mapped_column(String(100))
    failure_detail: Mapped[str | None] = mapped_column(String(500))
    result_counts: Mapped[dict[str, Any]] = mapped_column(
        JSON, nullable=False, default=dict, server_default=text("'{}'")
    )
    requested_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utcnow,
        onupdate=utcnow,
        server_default=func.now(),
    )

    participant: Mapped[Participant] = relationship(back_populates="jobs")
    raw_contribution: Mapped[RawContribution | None] = relationship(back_populates="jobs")
    source_connection: Mapped[SourceConnection | None] = relationship(back_populates="jobs")
    attempts: Mapped[list[JobAttempt]] = relationship(back_populates="job")


class JobAttempt(Base):
    __tablename__ = "job_attempts"
    __table_args__ = (
        UniqueConstraint("job_id", "attempt_number", name="uq_job_attempts_job_number"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    job_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("ingestion_jobs.id", ondelete="CASCADE"), nullable=False
    )
    attempt_number: Mapped[int] = mapped_column(Integer, nullable=False)
    claim_token: Mapped[str] = mapped_column(String(128), nullable=False)
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, server_default=func.now()
    )
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    outcome: Mapped[str | None] = mapped_column(String(30))
    failure_code: Mapped[str | None] = mapped_column(String(100))
    checkpoint: Mapped[dict[str, Any]] = mapped_column(
        JSON, nullable=False, default=dict, server_default=text("'{}'")
    )

    job: Mapped[IngestionJob] = relationship(back_populates="attempts")


class DatasetPartition(Base):
    """An immutable Parquet file revision.  Current visibility uses a separate pointer."""

    __tablename__ = "dataset_partitions"
    __table_args__ = (
        UniqueConstraint(
            "participant_id",
            "metric",
            "local_date",
            "revision",
            name="uq_dataset_partitions_revision",
        ),
        CheckConstraint("row_count > 0", name="ck_dataset_partitions_positive_rows"),
        CheckConstraint("conflict_count >= 0", name="ck_dataset_partitions_nonnegative_conflicts"),
        CheckConstraint("relative_path NOT LIKE '/%'", name="ck_dataset_partitions_relative_path"),
        Index("ix_dataset_partitions_lookup", "participant_id", "metric", "local_date"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    participant_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("participants.id", ondelete="RESTRICT"), nullable=False
    )
    metric: Mapped[PartitionMetric] = mapped_column(partition_metric_enum, nullable=False)
    local_date: Mapped[date] = mapped_column(Date, nullable=False)
    revision: Mapped[int] = mapped_column(Integer, nullable=False)
    relative_path: Mapped[str] = mapped_column(String(1024), nullable=False)
    content_digest: Mapped[str] = mapped_column(String(64), nullable=False)
    row_count: Mapped[int] = mapped_column(Integer, nullable=False)
    conflict_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    provenance: Mapped[ProvenanceKind] = mapped_column(provenance_kind_enum, nullable=False)
    input_lineage: Mapped[list[dict[str, str | None]]] = mapped_column(
        JSON, nullable=False, default=list, server_default=text("'[]'")
    )
    raw_contribution_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("raw_contributions.id", ondelete="SET NULL")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, server_default=func.now()
    )

    participant: Mapped[Participant] = relationship(back_populates="partitions")


class CurrentDatasetPartition(Base):
    """The current immutable partition pointer for one participant, metric, and local date."""

    __tablename__ = "current_dataset_partitions"
    __table_args__ = (
        UniqueConstraint(
            "participant_id", "metric", "local_date", name="uq_current_dataset_partitions_scope"
        ),
        UniqueConstraint("partition_id", name="uq_current_dataset_partitions_partition"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    participant_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("participants.id", ondelete="RESTRICT"), nullable=False
    )
    metric: Mapped[PartitionMetric] = mapped_column(partition_metric_enum, nullable=False)
    local_date: Mapped[date] = mapped_column(Date, nullable=False)
    partition_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("dataset_partitions.id", ondelete="RESTRICT"), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, server_default=func.now()
    )


class SourceObservationSnapshot(Base):
    """Immutable private source-row batch used by bounded current-source reconciliation.

    Display partitions intentionally contain only canonical observations.  This
    private typed Parquet inventory retains each current source candidate so a
    later revision of a canonical winner can reveal an unchanged peer without
    rereading historic canonical files or fabricating the peer's payload.
    """

    __tablename__ = "source_observation_snapshots"
    __table_args__ = (
        CheckConstraint("row_count > 0", name="ck_source_observation_snapshots_positive_rows"),
        CheckConstraint(
            "relative_path NOT LIKE '/%'", name="ck_source_observation_snapshots_relative_path"
        ),
        Index(
            "ix_source_observation_snapshots_lookup",
            "participant_id",
            "metric",
            "created_at",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    participant_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("participants.id", ondelete="RESTRICT"), nullable=False
    )
    metric: Mapped[PartitionMetric] = mapped_column(partition_metric_enum, nullable=False)
    relative_path: Mapped[str] = mapped_column(String(1024), nullable=False)
    content_digest: Mapped[str] = mapped_column(String(64), nullable=False)
    row_count: Mapped[int] = mapped_column(Integer, nullable=False)
    provenance: Mapped[ProvenanceKind] = mapped_column(provenance_kind_enum, nullable=False)
    raw_contribution_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("raw_contributions.id", ondelete="SET NULL")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, server_default=func.now()
    )


class CurrentObservationIdentity(Base):
    """Private lightweight source-key index for bounded replacement reconciliation."""

    __tablename__ = "current_observation_identities"
    __table_args__ = (
        UniqueConstraint(
            "participant_id",
            "metric",
            "source_origin",
            "source_key",
            name="uq_current_observation_identities_source_key",
        ),
        CheckConstraint(
            "source_row_index IS NULL OR source_row_index >= 0",
            name="ck_current_observation_identities_snapshot_row_index",
        ),
        Index("ix_current_observation_identities_partition", "partition_id"),
        Index(
            "ix_current_observation_identities_date",
            "participant_id",
            "metric",
            "local_date",
        ),
        Index(
            "ix_current_observation_identities_interval",
            "participant_id",
            "metric",
            "start_time_utc",
            "end_time_utc",
        ),
        Index(
            "ix_current_observation_identities_sample",
            "participant_id",
            "metric",
            "sample_time_utc",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    participant_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("participants.id", ondelete="RESTRICT"), nullable=False
    )
    metric: Mapped[PartitionMetric] = mapped_column(partition_metric_enum, nullable=False)
    source_origin: Mapped[str] = mapped_column(String(240), nullable=False)
    source_key: Mapped[str] = mapped_column(String(512), nullable=False)
    source_revision: Mapped[int] = mapped_column(BigInteger, nullable=False)
    semantic_digest: Mapped[str] = mapped_column(String(64), nullable=False)
    local_date: Mapped[date] = mapped_column(Date, nullable=False)
    source_snapshot_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("source_observation_snapshots.id", ondelete="RESTRICT")
    )
    source_row_index: Mapped[int | None] = mapped_column(Integer)
    start_time_utc: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    end_time_utc: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    sample_time_utc: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    partition_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("dataset_partitions.id", ondelete="SET NULL")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utcnow,
        onupdate=utcnow,
        server_default=func.now(),
    )


class DailySummaryRevision(Base):
    """Immutable daily summary/coverage revision, including permitted daily-only demo history."""

    __tablename__ = "daily_summary_revisions"
    __table_args__ = (
        UniqueConstraint(
            "participant_id", "metric", "local_date", "revision", name="uq_daily_summary_revisions"
        ),
        CheckConstraint(
            "observed_count IS NULL OR observed_count >= 0", name="ck_daily_summary_observed"
        ),
        CheckConstraint(
            "raw_observation_count IS NULL OR raw_observation_count >= 0",
            name="ck_daily_summary_raw_observed",
        ),
        CheckConstraint(
            "provenance <> 'demo_summary' OR "
            "(partition_id IS NULL AND raw_observation_count IS NULL)",
            name="ck_daily_summary_demo_no_raw",
        ),
        Index("ix_daily_summary_lookup", "participant_id", "metric", "local_date"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    participant_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("participants.id", ondelete="RESTRICT"), nullable=False
    )
    metric: Mapped[MetricName] = mapped_column(metric_name_enum, nullable=False)
    local_date: Mapped[date] = mapped_column(Date, nullable=False)
    revision: Mapped[int] = mapped_column(Integer, nullable=False)
    value_integer: Mapped[int | None] = mapped_column(BigInteger)
    value_decimal: Mapped[Decimal | None] = mapped_column(Numeric(24, 4))
    observed_count: Mapped[int | None] = mapped_column(Integer)
    raw_observation_count: Mapped[int | None] = mapped_column(Integer)
    conflict_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    provenance: Mapped[ProvenanceKind] = mapped_column(provenance_kind_enum, nullable=False)
    input_lineage: Mapped[list[dict[str, str | None]]] = mapped_column(
        JSON, nullable=False, default=list, server_default=text("'[]'")
    )
    partition_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("dataset_partitions.id", ondelete="SET NULL")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, server_default=func.now()
    )

    participant: Mapped[Participant] = relationship(back_populates="daily_summary_revisions")


class CurrentDailySummary(Base):
    __tablename__ = "current_daily_summaries"
    __table_args__ = (
        UniqueConstraint(
            "participant_id", "metric", "local_date", name="uq_current_daily_summaries_scope"
        ),
        UniqueConstraint("summary_revision_id", name="uq_current_daily_summaries_revision"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    participant_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("participants.id", ondelete="RESTRICT"), nullable=False
    )
    metric: Mapped[MetricName] = mapped_column(metric_name_enum, nullable=False)
    local_date: Mapped[date] = mapped_column(Date, nullable=False)
    summary_revision_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("daily_summary_revisions.id", ondelete="RESTRICT"), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, server_default=func.now()
    )


class SleepSessionRevision(Base):
    """A complete immutable sleep session version; stages are never appended in place."""

    __tablename__ = "sleep_session_revisions"
    __table_args__ = (
        UniqueConstraint(
            "participant_id",
            "source_origin",
            "source_key",
            "revision",
            name="uq_sleep_session_revisions_version",
        ),
        CheckConstraint("end_time_utc > start_time_utc", name="ck_sleep_session_positive_duration"),
        Index("ix_sleep_sessions_end_date", "participant_id", "end_local_date"),
        Index(
            "ix_sleep_sessions_interval",
            "participant_id",
            "start_time_utc",
            "end_time_utc",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    participant_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("participants.id", ondelete="RESTRICT"), nullable=False
    )
    source_origin: Mapped[str] = mapped_column(String(240), nullable=False)
    source_key: Mapped[str] = mapped_column(String(512), nullable=False)
    revision: Mapped[int] = mapped_column(Integer, nullable=False)
    source_revision: Mapped[int] = mapped_column(BigInteger, nullable=False)
    semantic_digest: Mapped[str] = mapped_column(String(64), nullable=False)
    start_time_utc: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    end_time_utc: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    start_offset_seconds: Mapped[int] = mapped_column(Integer, nullable=False)
    end_offset_seconds: Mapped[int] = mapped_column(Integer, nullable=False)
    end_local_date: Mapped[date] = mapped_column(Date, nullable=False)
    sleep_type: Mapped[SleepType] = mapped_column(sleep_type_enum, nullable=False)
    processed: Mapped[bool] = mapped_column(Boolean, nullable=False)
    stages_status: Mapped[SleepStagesStatus] = mapped_column(
        sleep_stages_status_enum, nullable=False
    )
    summary: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    provenance: Mapped[ProvenanceKind] = mapped_column(provenance_kind_enum, nullable=False)
    raw_contribution_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("raw_contributions.id", ondelete="SET NULL")
    )
    input_lineage: Mapped[list[dict[str, str | None]]] = mapped_column(
        JSON, nullable=False, default=list, server_default=text("'[]'")
    )
    quality_flags: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, server_default=func.now()
    )

    participant: Mapped[Participant] = relationship(back_populates="sleep_session_revisions")
    stages: Mapped[list[SleepStageRevision]] = relationship(back_populates="session_revision")


class SleepStageRevision(Base):
    __tablename__ = "sleep_stage_revisions"
    __table_args__ = (
        UniqueConstraint(
            "session_revision_id", "position", name="uq_sleep_stage_revision_position"
        ),
        CheckConstraint("end_time_utc > start_time_utc", name="ck_sleep_stage_positive_duration"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    session_revision_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("sleep_session_revisions.id", ondelete="CASCADE"), nullable=False
    )
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    start_time_utc: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    end_time_utc: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    start_offset_seconds: Mapped[int] = mapped_column(Integer, nullable=False)
    end_offset_seconds: Mapped[int] = mapped_column(Integer, nullable=False)
    stage_type: Mapped[str] = mapped_column(String(30), nullable=False)

    session_revision: Mapped[SleepSessionRevision] = relationship(back_populates="stages")


class CurrentSleepSession(Base):
    __tablename__ = "current_sleep_sessions"
    __table_args__ = (
        UniqueConstraint(
            "participant_id",
            "source_origin",
            "source_key",
            name="uq_current_sleep_sessions_source_key",
        ),
        UniqueConstraint("session_revision_id", name="uq_current_sleep_sessions_revision"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    participant_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("participants.id", ondelete="RESTRICT"), nullable=False
    )
    source_origin: Mapped[str] = mapped_column(String(240), nullable=False)
    source_key: Mapped[str] = mapped_column(String(512), nullable=False)
    session_revision_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("sleep_session_revisions.id", ondelete="RESTRICT"), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, server_default=func.now()
    )


class ExportJob(Base):
    """A cohort-owned durable export request with no fake patient owner."""

    __tablename__ = "export_jobs"
    __table_args__ = (
        CheckConstraint("participant_count > 0", name="ck_export_jobs_positive_participant_count"),
        CheckConstraint(
            "requested_end_date >= requested_start_date", name="ck_export_jobs_date_order"
        ),
        CheckConstraint("attempt_count >= 0", name="ck_export_jobs_nonnegative_attempts"),
        CheckConstraint("max_attempts > 0", name="ck_export_jobs_positive_max_attempts"),
        CheckConstraint(
            "(status = 'running' AND claim_token IS NOT NULL AND lease_expires_at IS NOT NULL) OR "
            "(status <> 'running' AND claim_token IS NULL)",
            name="ck_export_jobs_lease_state",
        ),
        CheckConstraint(
            "(artifact_relative_path IS NULL AND artifact_digest IS NULL "
            "AND artifact_size_bytes IS NULL) "
            "OR (artifact_relative_path IS NOT NULL AND artifact_digest IS NOT NULL "
            "AND artifact_size_bytes IS NOT NULL)",
            name="ck_export_jobs_artifact_state",
        ),
        CheckConstraint(
            "artifact_relative_path IS NULL OR artifact_relative_path NOT LIKE '/%'",
            name="ck_export_jobs_artifact_relative_path",
        ),
        Index("ix_export_jobs_claim", "status", "next_run_at", "created_at"),
        Index("ix_export_jobs_requester", "requested_by_user_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    study_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("studies.id", ondelete="RESTRICT"), nullable=False
    )
    requested_by_user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    requested_start_date: Mapped[date] = mapped_column(Date, nullable=False)
    requested_end_date: Mapped[date] = mapped_column(Date, nullable=False)
    measures: Mapped[list[str]] = mapped_column(
        JSON, nullable=False, default=list, server_default=text("'[]'")
    )
    resolution: Mapped[ExportResolution] = mapped_column(export_resolution_enum, nullable=False)
    participant_count: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[JobStatus] = mapped_column(
        job_status_enum, nullable=False, default=JobStatus.QUEUED, server_default=text("'queued'")
    )
    attempt_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    max_attempts: Mapped[int] = mapped_column(
        Integer, nullable=False, default=3, server_default=text("3")
    )
    next_run_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, server_default=func.now()
    )
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    claim_token: Mapped[str | None] = mapped_column(String(128), unique=True)
    claimed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_heartbeat_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    failure_code: Mapped[str | None] = mapped_column(String(100))
    failure_detail: Mapped[str | None] = mapped_column(String(500))
    snapshot_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    artifact_relative_path: Mapped[str | None] = mapped_column(String(1024))
    artifact_digest: Mapped[str | None] = mapped_column(String(64))
    artifact_size_bytes: Mapped[int | None] = mapped_column(BigInteger)
    warnings: Mapped[list[str]] = mapped_column(
        JSON, nullable=False, default=list, server_default=text("'[]'")
    )
    result_counts: Mapped[dict[str, int]] = mapped_column(
        JSON, nullable=False, default=dict, server_default=text("'{}'")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utcnow,
        onupdate=utcnow,
        server_default=func.now(),
    )


class ExportParticipant(Base):
    """Stable selected cohort membership, independent of later access changes."""

    __tablename__ = "export_participants"
    __table_args__ = (
        UniqueConstraint("export_job_id", "participant_id", name="uq_export_participants_scope"),
        Index("ix_export_participants_job", "export_job_id", "participant_code"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    export_job_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("export_jobs.id", ondelete="CASCADE"), nullable=False
    )
    participant_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("participants.id", ondelete="RESTRICT"), nullable=False
    )
    participant_code: Mapped[str] = mapped_column(String(48), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, server_default=func.now()
    )


class ExportAttempt(Base):
    __tablename__ = "export_attempts"
    __table_args__ = (
        UniqueConstraint("export_job_id", "attempt_number", name="uq_export_attempts_job_number"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    export_job_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("export_jobs.id", ondelete="CASCADE"), nullable=False
    )
    attempt_number: Mapped[int] = mapped_column(Integer, nullable=False)
    claim_token: Mapped[str] = mapped_column(String(128), nullable=False)
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, server_default=func.now()
    )
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    outcome: Mapped[str | None] = mapped_column(String(30))
    failure_code: Mapped[str | None] = mapped_column(String(100))
    checkpoint: Mapped[dict[str, int]] = mapped_column(
        JSON, nullable=False, default=dict, server_default=text("'{}'")
    )


class ExportInputRevision(Base):
    """An immutable revision inventory captured before export file generation."""

    __tablename__ = "export_input_revisions"
    __table_args__ = (
        UniqueConstraint(
            "export_job_id",
            "participant_id",
            "input_kind",
            "immutable_id",
            name="uq_export_input_revisions_scope",
        ),
        CheckConstraint("row_count >= 0", name="ck_export_input_revisions_nonnegative_rows"),
        CheckConstraint(
            "synthetic_status IN ('synthetic', 'non_synthetic', 'mixed')",
            name="ck_export_input_revisions_synthetic_status",
        ),
        Index("ix_export_input_revisions_job", "export_job_id", "input_kind", "participant_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    export_job_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("export_jobs.id", ondelete="CASCADE"), nullable=False
    )
    participant_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("participants.id", ondelete="RESTRICT"), nullable=False
    )
    input_kind: Mapped[str] = mapped_column(String(40), nullable=False)
    metric: Mapped[str | None] = mapped_column(String(30))
    local_date: Mapped[date | None] = mapped_column(Date)
    immutable_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    input_digest: Mapped[str] = mapped_column(String(64), nullable=False)
    input_provenance: Mapped[str] = mapped_column(String(30), nullable=False)
    synthetic_status: Mapped[str] = mapped_column(String(20), nullable=False)
    source_lineage: Mapped[list[dict[str, str | bool]]] = mapped_column(JSON, nullable=False)
    row_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, server_default=func.now()
    )


class DemoSeedMarker(Base):
    """One durable decision per participant for the fixed nonproduction demo seed."""

    __tablename__ = "demo_seed_markers"
    __table_args__ = (
        UniqueConstraint(
            "participant_id",
            "seed_version",
            name="uq_demo_seed_markers_participant_version",
        ),
        CheckConstraint(
            "daily_seed_state IN ('seeded', 'preserved_existing_data')",
            name="ck_demo_seed_markers_daily_state",
        ),
        CheckConstraint(
            "raw_seed_state IN ('pending', 'seeded', 'preserved_existing_data', "
            "'skipped_ineligible')",
            name="ck_demo_seed_markers_raw_state",
        ),
        Index("ix_demo_seed_markers_version", "seed_version", "participant_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    participant_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("participants.id", ondelete="RESTRICT"), nullable=False
    )
    seed_version: Mapped[str] = mapped_column(String(50), nullable=False)
    anchor_end_date: Mapped[date] = mapped_column(Date, nullable=False)
    daily_seed_state: Mapped[str] = mapped_column(String(30), nullable=False)
    raw_seed_state: Mapped[str] = mapped_column(
        String(30), nullable=False, default="pending", server_default=text("'pending'")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utcnow,
        onupdate=utcnow,
        server_default=func.now(),
    )
