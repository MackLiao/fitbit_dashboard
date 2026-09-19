"""Typed request and response contracts exposed through the OpenAPI document."""

from __future__ import annotations

import uuid
from datetime import datetime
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
    JobKind,
    JobStatus,
    MembershipRole,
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


class APIModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class HealthResponse(APIModel):
    status: str
    service: str


class RuntimeConfigResponse(APIModel):
    """Safe public capability flags, intentionally excluding environment secrets."""

    demo_mode: bool
    mock_provider_available: bool
    live_google_available: bool
    synthetic_archive_import_available: bool


class LoginRequest(APIModel):
    email: EmailAddress
    password: str = Field(min_length=1, max_length=256)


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
    name: str | None = Field(default=None, min_length=1, max_length=240)
    is_active: bool | None = None


class StudyResponse(APIModel):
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
    document_version: Literal["demo-nonproduction-v1"] = DEMO_CONSENT_DOCUMENT_VERSION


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


class SourceConnectResponse(APIModel):
    source: SourceStatusResponse
    job: JobReceipt


class ProviderAvailabilityResponse(APIModel):
    demo_mode: bool
    mock_available: bool
    live_google_available: bool
    synthetic_notice: str
