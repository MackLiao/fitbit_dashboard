"""Patient-owned participation, consent, and study-sharing controls."""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from sqlalchemy import select
from sqlalchemy.orm import Session as OrmSession
from sqlalchemy.orm import joinedload

from app.access import get_owned_enrollment, latest_consent
from app.api.dependencies import AuthContext, csrf_auth, current_auth, participant_id_for_user
from app.config import DEMO_CONSENT_DOCUMENT_VERSION, DEMO_CONSENT_NOTICE, Settings
from app.db import DatabaseSession
from app.models import (
    ConsentRecord,
    ConsentStatus,
    Enrollment,
    EnrollmentStatus,
    MetricName,
    Participant,
    Study,
)
from app.research import (
    ResearchLimitError,
    available_date_range,
    available_raw_detail_dates,
    daily_trends,
    descriptive_comparison,
    intraday_heart_rate,
    intraday_steps,
    metric_coverage,
    participant_date_coverage,
    sleep_sessions,
)
from app.schemas import (
    AvailableDateRangeResponse,
    ConsentGrantRequest,
    DailyTrendResponse,
    DescriptiveComparisonResponse,
    DetailDatesResponse,
    IntradayHeartRateResponse,
    IntradayStepsResponse,
    MetricCoverageResponse,
    MetricDateAvailabilityResponse,
    PatientParticipationResponse,
    SharingUpdateRequest,
    SleepSessionsResponse,
)
from app.security import record_audit
from app.storage import PrivateStorage, StoragePathError

router = APIRouter(prefix="/api/patient", tags=["patient participation"])


def _demo_consent_available(settings: Settings, enrollment: Enrollment) -> bool:
    return bool(
        not enrollment.study.consent_version
        and settings.demo_mode
        and settings.app_env != "production"
        and enrollment.status != EnrollmentStatus.WITHDRAWN
        and enrollment.is_eligible
    )


def _participation_response(
    db: OrmSession, enrollment: Enrollment, settings: Settings
) -> PatientParticipationResponse:
    consent = latest_consent(db, enrollment.id)
    return PatientParticipationResponse(
        enrollment_id=enrollment.id,
        study_id=enrollment.study_id,
        study_code=enrollment.study.code,
        study_name=enrollment.study.name,
        status=enrollment.status,
        is_eligible=enrollment.is_eligible,
        sharing_enabled=enrollment.sharing_enabled,
        consent_status=consent.status if consent else None,
        consent_document_version=consent.document_version if consent else None,
        demo_consent_available=_demo_consent_available(settings, enrollment),
        real_consent_available=bool(
            enrollment.study.is_active
            and enrollment.study.consent_version
            and enrollment.study.consent_text
            and enrollment.is_eligible
            and enrollment.status != EnrollmentStatus.WITHDRAWN
        ),
        offered_consent_version=enrollment.study.consent_version,
        offered_consent_text=enrollment.study.consent_text,
        consent_notice=(
            "Review the study document before agreeing to collection and sharing."
            if enrollment.study.consent_version
            else DEMO_CONSENT_NOTICE
        ),
    )


def _daily_response(rows) -> DailyTrendResponse:
    return DailyTrendResponse(
        rows=rows,
        units={
            "steps": "steps",
            "heart_rate": "beats per minute",
            "sleep": "minutes asleep",
        },
        aggregation={
            "steps": "daily sum of canonical step intervals",
            "heart_rate": "mean of observed heart-rate samples; not resting heart rate",
            "sleep": "decimal minutes asleep and separate canonical session count",
        },
        time_basis="participant local calendar date",
        observation_availability=(
            "coverage means current stored records, not device wear or protocol adherence"
        ),
        missing_convention="missing dates are absent; recorded zero remains a value",
    )


def _coverage_response(item) -> MetricCoverageResponse:
    return MetricCoverageResponse(
        **item.__dict__,
        availability_meaning=(
            "available current records; this is not a measure of device wear or adherence"
        ),
    )


def _date_range_response(item) -> AvailableDateRangeResponse:
    return AvailableDateRangeResponse(
        **item.__dict__,
        time_basis="participant local calendar date",
        availability_meaning=(
            "current stored records, not device wear or protocol adherence; null means no records"
        ),
    )


def _comparison_response(item) -> DescriptiveComparisonResponse:
    return DescriptiveComparisonResponse(
        **item.__dict__,
        units=_comparison_units(item.metric),
        time_basis="participant local calendar date",
        observation_availability=(
            "available daily records used for this calculation; this is not a measure of device "
            "wear or protocol adherence"
        ),
        missing_convention=(
            "available_days counts current daily records; value_days counts non-null daily values "
            "used by the calculation; a null session_count remains unknown"
        ),
    )


def _comparison_units(metric: MetricName) -> str:
    return {
        MetricName.STEPS: "steps",
        MetricName.HEART_RATE: "beats per minute",
        MetricName.SLEEP: "minutes asleep",
    }[metric]


def _sleep_response(rows) -> SleepSessionsResponse:
    return SleepSessionsResponse(
        rows=rows,
        units={"asleep_minutes": "minutes asleep"},
        aggregation=(
            "canonical current sleep sessions with separate session count in daily summaries"
        ),
        time_basis="UTC instants with original offsets; sessions selected by local end date",
        missing_convention=(
            "pending or unavailable sleep duration is null; no session record is represented "
            "by no row"
        ),
    )


def _owned_data_participant_id(db: OrmSession, auth: AuthContext) -> uuid.UUID:
    participant_id = participant_id_for_user(db, auth.user.id)
    if participant_id is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="A patient participant record is required for this route.",
        )
    return participant_id


@router.get("/data/daily", response_model=DailyTrendResponse)
def own_daily(
    start_date: date,
    end_date: date,
    response: Response,
    db: DatabaseSession,
    auth: AuthContext = Depends(current_auth),
) -> DailyTrendResponse:
    """Patient data remains readable after study withdrawal because it is self-owned."""

    response.headers["Cache-Control"] = "no-store"
    participant_id = _owned_data_participant_id(db, auth)
    try:
        rows = daily_trends(
            db,
            auth.user,
            participant_id,
            start_date=start_date,
            end_date=end_date,
        )
    except ResearchLimitError as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(error),
        ) from error
    return _daily_response(rows)


@router.get("/data/coverage", response_model=list[MetricCoverageResponse])
def own_coverage(
    start_date: date,
    end_date: date,
    response: Response,
    db: DatabaseSession,
    auth: AuthContext = Depends(current_auth),
) -> list[MetricCoverageResponse]:
    response.headers["Cache-Control"] = "no-store"
    try:
        coverage = metric_coverage(
            db,
            auth.user,
            _owned_data_participant_id(db, auth),
            start_date=start_date,
            end_date=end_date,
        )
    except ResearchLimitError as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(error),
        ) from error
    return [_coverage_response(item) for item in coverage]


@router.get("/data/date-coverage", response_model=list[MetricDateAvailabilityResponse])
def own_date_coverage(
    start_date: date,
    end_date: date,
    response: Response,
    db: DatabaseSession,
    auth: AuthContext = Depends(current_auth),
) -> list[MetricDateAvailabilityResponse]:
    response.headers["Cache-Control"] = "no-store"
    try:
        return list(
            participant_date_coverage(
                db,
                auth.user,
                _owned_data_participant_id(db, auth),
                start_date=start_date,
                end_date=end_date,
            )
        )
    except ResearchLimitError as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(error),
        ) from error


@router.get("/data/available-range", response_model=AvailableDateRangeResponse)
def own_available_range(
    response: Response,
    db: DatabaseSession,
    auth: AuthContext = Depends(current_auth),
) -> AvailableDateRangeResponse:
    response.headers["Cache-Control"] = "no-store"
    try:
        result = available_date_range(db, auth.user, _owned_data_participant_id(db, auth))
    except ResearchLimitError as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(error),
        ) from error
    return _date_range_response(result)


@router.get("/data/comparison", response_model=list[DescriptiveComparisonResponse])
def own_comparison(
    start_date: date,
    end_date: date,
    response: Response,
    db: DatabaseSession,
    auth: AuthContext = Depends(current_auth),
    metrics: list[MetricName] | None = Query(default=None),
) -> list[DescriptiveComparisonResponse]:
    response.headers["Cache-Control"] = "no-store"
    try:
        rows = descriptive_comparison(
            db,
            auth.user,
            None,
            participant_ids=(_owned_data_participant_id(db, auth),),
            start_date=start_date,
            end_date=end_date,
            metrics=tuple(metrics) if metrics else None,
        )
    except ResearchLimitError as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(error),
        ) from error
    return [_comparison_response(item) for item in rows]


@router.get("/data/detail-dates", response_model=DetailDatesResponse)
def own_detail_dates(
    metric: MetricName,
    start_date: date,
    end_date: date,
    response: Response,
    db: DatabaseSession,
    auth: AuthContext = Depends(current_auth),
) -> DetailDatesResponse:
    response.headers["Cache-Control"] = "no-store"
    try:
        local_dates = available_raw_detail_dates(
            db,
            auth.user,
            _owned_data_participant_id(db, auth),
            metric=metric,
            start_date=start_date,
            end_date=end_date,
        )
    except ResearchLimitError as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(error),
        ) from error
    return DetailDatesResponse(
        metric=metric,
        local_dates=local_dates,
        time_basis="participant local calendar date",
        observation_availability=(
            "only current stored raw partitions or canonical sleep sessions appear; daily-only "
            "history has none"
        ),
    )


@router.get("/data/intraday/steps", response_model=IntradayStepsResponse)
def own_steps(
    local_date: date,
    request: Request,
    response: Response,
    db: DatabaseSession,
    auth: AuthContext = Depends(current_auth),
) -> IntradayStepsResponse:
    response.headers["Cache-Control"] = "no-store"
    try:
        series = intraday_steps(
            db,
            PrivateStorage(request.app.state.settings.private_storage_root),
            auth.user,
            _owned_data_participant_id(db, auth),
            local_date=local_date,
        )
    except ResearchLimitError as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(error),
        ) from error
    except StoragePathError as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="The selected detail is unavailable.",
        ) from error
    return IntradayStepsResponse(
        local_date=local_date,
        rows=series.rows,
        original_observation_count=series.original_observation_count,
        units={"count": "steps"},
        aggregation=series.aggregation,
        provenance=series.provenance,
        time_basis=(
            "UTC instants with original start and end offsets; date selected by local start date"
        ),
        missing_convention="no raw partition means no rows; no gap interpolation is applied",
    )


@router.get("/data/intraday/heart-rate", response_model=IntradayHeartRateResponse)
def own_heart_rate(
    local_date: date,
    request: Request,
    response: Response,
    db: DatabaseSession,
    auth: AuthContext = Depends(current_auth),
) -> IntradayHeartRateResponse:
    response.headers["Cache-Control"] = "no-store"
    try:
        series = intraday_heart_rate(
            db,
            PrivateStorage(request.app.state.settings.private_storage_root),
            auth.user,
            _owned_data_participant_id(db, auth),
            local_date=local_date,
        )
    except ResearchLimitError as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(error),
        ) from error
    except StoragePathError as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="The selected detail is unavailable.",
        ) from error
    return IntradayHeartRateResponse(
        local_date=local_date,
        rows=series.rows,
        original_observation_count=series.original_observation_count,
        units={"beats_per_minute": "beats per minute"},
        aggregation=series.aggregation,
        provenance=series.provenance,
        time_basis="UTC sample instants with original offsets; date selected by local sample date",
        missing_convention="no raw partition means no rows; no gap interpolation is applied",
    )


@router.get("/data/sleep", response_model=SleepSessionsResponse)
def own_sleep(
    start_date: date,
    end_date: date,
    response: Response,
    db: DatabaseSession,
    auth: AuthContext = Depends(current_auth),
) -> SleepSessionsResponse:
    response.headers["Cache-Control"] = "no-store"
    try:
        rows = sleep_sessions(
            db,
            auth.user,
            _owned_data_participant_id(db, auth),
            start_date=start_date,
            end_date=end_date,
        )
    except ResearchLimitError as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(error),
        ) from error
    return _sleep_response(rows)


@router.get("/participation", response_model=list[PatientParticipationResponse])
def list_participation(
    request: Request,
    db: DatabaseSession,
    auth: AuthContext = Depends(current_auth),
) -> list[PatientParticipationResponse]:
    enrollments = list(
        db.scalars(
            select(Enrollment)
            .join(Participant, Participant.id == Enrollment.participant_id)
            .options(joinedload(Enrollment.study))
            .where(Participant.user_id == auth.user.id)
            .order_by(Enrollment.enrolled_at.desc())
        )
    )
    return [
        _participation_response(db, enrollment, request.app.state.settings)
        for enrollment in enrollments
    ]


@router.post("/enrollments/{enrollment_id}/consent", response_model=PatientParticipationResponse)
def grant_consent(
    enrollment_id: uuid.UUID,
    payload: ConsentGrantRequest,
    request: Request,
    db: DatabaseSession,
    auth: AuthContext = Depends(csrf_auth),
) -> PatientParticipationResponse:
    settings = request.app.state.settings
    enrollment = get_owned_enrollment(db, auth.user, enrollment_id, lock_for_update=True)
    if enrollment.status == EnrollmentStatus.WITHDRAWN:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Withdrawn participation cannot be reconsented.",
        )
    if not enrollment.is_eligible:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="This participation is not eligible."
        )
    study = db.scalar(select(Study).where(Study.id == enrollment.study_id).with_for_update())
    if not study or not study.is_active:
        raise HTTPException(status_code=409, detail="The study is inactive.")
    real_document = bool(study.consent_version and study.consent_text)
    if real_document:
        if payload.document_version != study.consent_version:
            raise HTTPException(
                status_code=409, detail="The consent document changed. Review it again."
            )
    elif settings.app_env == "production" or not settings.demo_mode:
        raise HTTPException(status_code=403, detail="A study consent document is required.")
    elif payload.document_version != DEMO_CONSENT_DOCUMENT_VERSION:
        raise HTTPException(status_code=422, detail="The consent document is unavailable.")
    latest = latest_consent(db, enrollment.id)
    enrollment.status = EnrollmentStatus.ACTIVE
    consent = ConsentRecord(
        enrollment_id=enrollment.id,
        revision=(latest.revision if latest else 0) + 1,
        document_version=payload.document_version,
        document_text=study.consent_text if real_document else None,
        status=ConsentStatus.GRANTED,
        recorded_by_user_id=auth.user.id,
    )
    db.add(consent)
    record_audit(
        db,
        event_type="consent.granted",
        target_type="enrollment",
        target_id=enrollment.id,
        actor_user_id=auth.user.id,
        study_id=enrollment.study_id,
        details={"document_version": payload.document_version},
    )
    db.flush()
    return _participation_response(db, enrollment, settings)


@router.post("/enrollments/{enrollment_id}/sharing", response_model=PatientParticipationResponse)
def update_sharing(
    enrollment_id: uuid.UUID,
    payload: SharingUpdateRequest,
    request: Request,
    db: DatabaseSession,
    auth: AuthContext = Depends(csrf_auth),
) -> PatientParticipationResponse:
    from app.access import real_consent_matches

    enrollment = get_owned_enrollment(db, auth.user, enrollment_id, lock_for_update=True)
    latest = latest_consent(db, enrollment.id)
    if payload.enabled and (
        enrollment.status != EnrollmentStatus.ACTIVE
        or not enrollment.is_eligible
        or latest is None
        or latest.status != ConsentStatus.GRANTED
        or (enrollment.study.consent_version and not real_consent_matches(enrollment.study, latest))
    ):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "Active, eligible participation with current consent is required before sharing."
            ),
        )
    enrollment.sharing_enabled = payload.enabled
    record_audit(
        db,
        event_type="sharing.updated",
        target_type="enrollment",
        target_id=enrollment.id,
        actor_user_id=auth.user.id,
        study_id=enrollment.study_id,
        details={"sharing_enabled": enrollment.sharing_enabled},
    )
    db.flush()
    return _participation_response(db, enrollment, request.app.state.settings)


@router.post("/enrollments/{enrollment_id}/withdraw", response_model=PatientParticipationResponse)
def withdraw_participation(
    enrollment_id: uuid.UUID,
    request: Request,
    db: DatabaseSession,
    auth: AuthContext = Depends(csrf_auth),
) -> PatientParticipationResponse:
    enrollment = get_owned_enrollment(db, auth.user, enrollment_id, lock_for_update=True)
    if enrollment.status != EnrollmentStatus.WITHDRAWN:
        latest = latest_consent(db, enrollment.id)
        enrollment.status = EnrollmentStatus.WITHDRAWN
        enrollment.sharing_enabled = False
        enrollment.withdrawn_at = datetime.now(UTC)
        db.add(
            ConsentRecord(
                enrollment_id=enrollment.id,
                revision=(latest.revision if latest else 0) + 1,
                document_version=latest.document_version if latest else "withdrawal",
                status=ConsentStatus.WITHDRAWN,
                recorded_by_user_id=auth.user.id,
            )
        )
        record_audit(
            db,
            event_type="participation.withdrawn",
            target_type="enrollment",
            target_id=enrollment.id,
            actor_user_id=auth.user.id,
            study_id=enrollment.study_id,
            details={"sharing_enabled": False},
        )
    db.flush()
    return _participation_response(db, enrollment, request.app.state.settings)
