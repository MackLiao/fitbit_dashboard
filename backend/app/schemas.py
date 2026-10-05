"""Typed request and response contracts exposed through the OpenAPI document."""

from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Literal

from email_validator import EmailNotValidError, validate_email
from pydantic import (
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    WithJsonSchema,
    field_validator,
    model_validator,
)

from app.config import DEMO_CONSENT_DOCUMENT_VERSION
from app.models import (
    ConsentStatus,
    EnrollmentStatus,
    ExportResolution,
    JobKind,
    JobStatus,
    MembershipRole,
    MetricName,
    SourceConnectionStatus,
    SourceProvider,
)


def _validate_email(value: object) -> str:
    try:
        return validate_email(
            str(value), check_deliverability=False, test_environment=True
        ).normalized
    except EmailNotValidError as error:
        raise ValueError(str(error)) from error


EmailAddress = Annotated[
    str,
    BeforeValidator(_validate_email),
    WithJsonSchema({"type": "string", "format": "email"}),
]
SyntheticStatus = Literal["synthetic", "non_synthetic", "mixed"]
MAX_PASSWORD_LENGTH = 256


class APIModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class HealthResponse(APIModel):
    status: str
    service: str


class ReadinessResponse(HealthResponse):
    """A safe readiness response after database and migration validation."""

    schema_revision: str


class ReadinessFailureResponse(HealthResponse):
    """A deliberately non-diagnostic readiness failure for launchers."""

    detail: str


class RuntimeConfigResponse(APIModel):
    """Safe public capability flags, intentionally excluding environment secrets."""

    demo_mode: bool
    mock_provider_available: bool
    live_google_available: bool
    synthetic_archive_import_available: bool


class LoginRequest(APIModel):
    email: EmailAddress
    password: str = Field(min_length=1, max_length=MAX_PASSWORD_LENGTH)


class RoleAssignment(APIModel):
    role: MembershipRole
    study_id: uuid.UUID | None
    study_code: str | None = None


class CurrentUserResponse(APIModel):
    id: uuid.UUID
    email: EmailAddress
    roles: list[RoleAssignment]
    participant_id: uuid.UUID | None = None
    csrf_token: str


class LoginResponse(CurrentUserResponse):
    pass


class InvitationAcceptRequest(APIModel):
    token: str = Field(min_length=1, max_length=512)
    password: str | None = Field(default=None, min_length=1, max_length=256)


class InvitationAcceptanceResponse(APIModel):
    account_created: bool
    requires_login: bool
    email: EmailAddress
    enrollment_id: uuid.UUID | None = None
    participant_code: str | None = None
    csrf_token: str | None = None


class StudyCreateRequest(APIModel):
    code: str = Field(min_length=2, max_length=48, pattern=r"^[A-Za-z0-9_-]+$")
    name: str = Field(min_length=1, max_length=240)

    @field_validator("code")
    @classmethod
    def normalize_code(cls, value: str) -> str:
        return value.upper()


class StudyUpdateRequest(APIModel):
    consent_version: str | None = Field(
        default=None, min_length=1, max_length=100, pattern=r"^[A-Za-z0-9._-]+$"
    )
    consent_text: str | None = Field(default=None, min_length=20, max_length=50000)
    name: str | None = Field(default=None, min_length=1, max_length=240)
    is_active: bool | None = None


class StudyResponse(APIModel):
    consent_version: str | None = None
    consent_text: str | None = None
    id: uuid.UUID
    code: str
    name: str
    is_active: bool
    created_at: datetime


class AdminUserResponse(APIModel):
    id: uuid.UUID
    email: EmailAddress
    is_active: bool
    created_at: datetime


class AdminUserUpdateRequest(APIModel):
    is_active: bool


class InvitationCreateRequest(APIModel):
    email: EmailAddress
    role: MembershipRole
    study_id: uuid.UUID | None = None
    expires_in_hours: int = Field(default=168, ge=1, le=24 * 30)

    @model_validator(mode="after")
    def validate_scope(self) -> InvitationCreateRequest:
        if self.role == MembershipRole.ADMIN and self.study_id is not None:
            raise ValueError("Admin invitations are global and cannot name a study.")
        if (
            self.role in (MembershipRole.RESEARCHER, MembershipRole.PATIENT)
            and self.study_id is None
        ):
            raise ValueError("Researcher and patient invitations must name a study.")
        return self


class InvitationResponse(APIModel):
    id: uuid.UUID
    email: EmailAddress
    role: MembershipRole
    study_id: uuid.UUID | None
    expires_at: datetime
    accepted_at: datetime | None
    revoked_at: datetime | None
    created_at: datetime


class CreatedInvitationResponse(InvitationResponse):
    token: str
    acceptance_url: str


class MembershipCreateRequest(APIModel):
    user_id: uuid.UUID
    role: MembershipRole
    study_id: uuid.UUID | None = None

    @model_validator(mode="after")
    def validate_scope(self) -> MembershipCreateRequest:
        if self.role == MembershipRole.PATIENT:
            raise ValueError("Patient participation is created through a patient invitation.")
        if self.role == MembershipRole.ADMIN and self.study_id is not None:
            raise ValueError("Admin memberships are global and cannot name a study.")
        if self.role == MembershipRole.RESEARCHER and self.study_id is None:
            raise ValueError("Researcher memberships must name a study.")
        return self


class MembershipUpdateRequest(APIModel):
    is_active: bool | None = None
    role: MembershipRole | None = None

    @field_validator("role")
    @classmethod
    def reject_patient_memberships(cls, value: MembershipRole | None) -> MembershipRole | None:
        if value == MembershipRole.PATIENT:
            raise ValueError("Patient participation is not a membership role.")
        return value


class MembershipResponse(APIModel):
    id: uuid.UUID
    user_id: uuid.UUID
    study_id: uuid.UUID | None
    role: MembershipRole
    is_active: bool
    created_at: datetime


class ConsentGrantRequest(APIModel):
    document_version: str = Field(
        default=DEMO_CONSENT_DOCUMENT_VERSION, min_length=1, max_length=100
    )


class SharingUpdateRequest(APIModel):
    enabled: bool


class PatientParticipationResponse(APIModel):
    enrollment_id: uuid.UUID
    study_id: uuid.UUID
    study_code: str
    study_name: str
    status: EnrollmentStatus
    is_eligible: bool
    sharing_enabled: bool
    consent_status: ConsentStatus | None
    consent_document_version: str | None
    real_consent_available: bool = False
    offered_consent_version: str | None = None
    offered_consent_text: str | None = None
    demo_consent_available: bool
    consent_notice: str


class AuditEventResponse(APIModel):
    id: uuid.UUID
    actor_user_id: uuid.UUID | None
    study_id: uuid.UUID | None
    event_type: str
    target_type: str
    target_id: uuid.UUID | None
    created_at: datetime


class JobReceipt(APIModel):
    id: uuid.UUID
    kind: JobKind
    status: JobStatus
    attempt_count: int
    max_attempts: int
    created_at: datetime
    completed_at: datetime | None
    failure_code: str | None
    failure_detail: str | None
    result_counts: dict[str, int]


class SourceStatusResponse(APIModel):
    id: uuid.UUID
    provider: SourceProvider
    is_mock: bool
    status: SourceConnectionStatus
    next_sync_at: datetime | None
    last_synced_at: datetime | None
    last_error_code: str | None
    disconnected_at: datetime | None
    granted_metrics: list[str] = Field(default_factory=list)
    backfill_complete: bool | None = None
    history_next_date: date | None = None


class SourceConnectResponse(APIModel):
    source: SourceStatusResponse
    job: JobReceipt


class ProviderAvailabilityResponse(APIModel):
    demo_mode: bool
    mock_available: bool
    live_google_available: bool
    synthetic_notice: str


# Research data contracts deliberately distinguish local calendar dates from
# timestamp instants.  These models contain coded participant identities only.
class ResearchStudyResponse(APIModel):
    id: uuid.UUID
    code: str


class ResearchParticipantResponse(APIModel):
    id: uuid.UUID
    participant_code: str


class DailyTrendRowResponse(APIModel):
    local_date: date
    metric: MetricName
    value_integer: int | None
    value_decimal: Decimal | None
    observed_count: int | None
    raw_observation_count: int | None
    provenance: str
    conflict_count: int
    summary_revision_id: uuid.UUID


class DailyTrendResponse(APIModel):
    rows: list[DailyTrendRowResponse]
    units: dict[str, str]
    aggregation: dict[str, str]
    time_basis: str
    observation_availability: str
    missing_convention: str


class MetricCoverageResponse(APIModel):
    metric: MetricName
    first_date: date
    last_date: date
    available_days: int
    raw_detail_days: int
    raw_detail_session_count: int | None
    availability_meaning: str


class CohortCoverageResponse(APIModel):
    participant_id: uuid.UUID
    participant_code: str
    coverage: list[MetricCoverageResponse]


class MetricDateAvailabilityResponse(APIModel):
    local_date: date
    metric: MetricName
    daily_available: bool
    raw_detail_available: bool
    raw_detail_session_count: int | None
    provenance: str | None


class CohortDateCoverageResponse(APIModel):
    participant_id: uuid.UUID
    participant_code: str
    rows: list[MetricDateAvailabilityResponse]
    availability_meaning: str


class AvailableDateRangeResponse(APIModel):
    daily_first_date: date | None
    daily_last_date: date | None
    raw_first_date: date | None
    raw_last_date: date | None
    time_basis: str
    availability_meaning: str


class CohortAvailableDateRangeResponse(APIModel):
    participant_count: int
    daily_first_date: date | None
    daily_last_date: date | None
    raw_first_date: date | None
    raw_last_date: date | None
    time_basis: str
    availability_meaning: str


class DescriptiveComparisonResponse(APIModel):
    participant_id: uuid.UUID
    participant_code: str
    metric: MetricName
    available_days: int
    value_days: int
    value_integer: int | None
    value_decimal: Decimal | None
    session_count: int | None
    aggregation: str
    units: str
    provenance: list[str]
    synthetic_status: SyntheticStatus
    time_basis: str
    observation_availability: str
    missing_convention: str


class DetailDatesResponse(APIModel):
    metric: MetricName
    local_dates: list[date]
    time_basis: str
    observation_availability: str


class IntradayStepsRowResponse(APIModel):
    start_time_utc: datetime
    end_time_utc: datetime
    start_offset_seconds: int
    end_offset_seconds: int
    count: int


class IntradayHeartRateRowResponse(APIModel):
    sample_time_utc: datetime
    offset_seconds: int
    beats_per_minute: Decimal


class IntradayStepsResponse(APIModel):
    local_date: date
    rows: list[IntradayStepsRowResponse]
    original_observation_count: int
    units: dict[str, str]
    aggregation: str
    provenance: str | None
    time_basis: str
    missing_convention: str


class IntradayHeartRateResponse(APIModel):
    local_date: date
    rows: list[IntradayHeartRateRowResponse]
    original_observation_count: int
    units: dict[str, str]
    aggregation: str
    provenance: str | None
    time_basis: str
    missing_convention: str


class SleepStageResponse(APIModel):
    position: int
    start_time_utc: datetime
    end_time_utc: datetime
    start_offset_seconds: int
    end_offset_seconds: int
    stage_type: str


class SleepSessionResponse(APIModel):
    session_revision_id: uuid.UUID
    contributing_revision_ids: list[uuid.UUID]
    end_local_date: date
    start_time_utc: datetime
    end_time_utc: datetime
    start_offset_seconds: int
    end_offset_seconds: int
    sleep_type: str
    processed: bool
    stages_status: str
    asleep_minutes: Decimal | None
    provenance: str
    synthetic: bool | None
    synthetic_status: SyntheticStatus
    stages: list[SleepStageResponse]


class SleepSessionsResponse(APIModel):
    rows: list[SleepSessionResponse]
    units: dict[str, str]
    aggregation: str
    time_basis: str
    missing_convention: str


class ExportCreateRequest(APIModel):
    participant_ids: list[uuid.UUID] = Field(min_length=1, max_length=100)
    start_date: date
    end_date: date
    measures: list[MetricName] = Field(min_length=1, max_length=3)
    resolution: ExportResolution

    @model_validator(mode="after")
    def validate_selection(self) -> ExportCreateRequest:
        if len(set(self.participant_ids)) != len(self.participant_ids):
            raise ValueError("participant_ids must not contain duplicates")
        if len(set(self.measures)) != len(self.measures):
            raise ValueError("measures must not contain duplicates")
        if self.end_date < self.start_date:
            raise ValueError("end_date must be on or after start_date")
        return self


class ExportReceipt(APIModel):
    id: uuid.UUID
    study_id: uuid.UUID
    requested_start_date: date
    requested_end_date: date
    measures: list[str]
    resolution: ExportResolution
    participant_count: int
    status: JobStatus
    attempt_count: int
    max_attempts: int
    created_at: datetime
    completed_at: datetime | None
    failure_code: str | None
    failure_detail: str | None
    warnings: list[str]
    result_counts: dict[str, int]
