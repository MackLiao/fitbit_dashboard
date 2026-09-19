"""Coded, study-scoped researcher data routes."""

from __future__ import annotations

import uuid
from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status

from app.api.dependencies import AuthContext, current_auth
from app.db import DatabaseSession
from app.models import MetricName
from app.research import (
    ResearchLimitError,
    available_date_range,
    available_raw_detail_dates,
    cohort_available_date_range,
    cohort_coverage,
    cohort_date_coverage,
    daily_trends,
    descriptive_comparison,
    intraday_heart_rate,
    intraday_steps,
    list_research_participants,
    list_research_studies,
    metric_coverage,
    sleep_sessions,
)
from app.schemas import (
    AvailableDateRangeResponse,
    CohortAvailableDateRangeResponse,
    CohortCoverageResponse,
    CohortDateCoverageResponse,
    DailyTrendResponse,
    DescriptiveComparisonResponse,
    DetailDatesResponse,
    IntradayHeartRateResponse,
    IntradayStepsResponse,
    MetricCoverageResponse,
    ResearchParticipantResponse,
    ResearchStudyResponse,
    SleepSessionsResponse,
)
from app.storage import PrivateStorage, StoragePathError

router = APIRouter(prefix="/api/research", tags=["research data"])


def _no_store(response: Response) -> None:
    response.headers["Cache-Control"] = "no-store"


def _limit_error(error: ResearchLimitError) -> HTTPException:
    return HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(error))


def daily_response(rows) -> DailyTrendResponse:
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


def coverage_response(item) -> MetricCoverageResponse:
    return MetricCoverageResponse(
        **item.__dict__,
        availability_meaning=(
            "available current records; this is not a measure of device wear or adherence"
        ),
    )


def date_range_response(item) -> AvailableDateRangeResponse:
    return AvailableDateRangeResponse(
        **item.__dict__,
        time_basis="participant local calendar date",
        availability_meaning=(
            "current stored records, not device wear or protocol adherence; null means no records"
        ),
    )


def comparison_response(item) -> DescriptiveComparisonResponse:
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


def sleep_response(rows) -> SleepSessionsResponse:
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


@router.get("/studies", response_model=list[ResearchStudyResponse])
def studies(
    response: Response,
    db: DatabaseSession,
    auth: AuthContext = Depends(current_auth),
) -> list[ResearchStudyResponse]:
    _no_store(response)
    return list_research_studies(db, auth.user)


@router.get("/studies/{study_id}/participants", response_model=list[ResearchParticipantResponse])
def participants(
    study_id: uuid.UUID,
    response: Response,
    db: DatabaseSession,
    auth: AuthContext = Depends(current_auth),
) -> list[ResearchParticipantResponse]:
    _no_store(response)
    return list_research_participants(db, auth.user, study_id)


@router.get(
    "/studies/{study_id}/participants/{participant_id}/daily",
    response_model=DailyTrendResponse,
)
def participant_daily(
    study_id: uuid.UUID,
    participant_id: uuid.UUID,
    start_date: date,
    end_date: date,
    response: Response,
    db: DatabaseSession,
    auth: AuthContext = Depends(current_auth),
    metrics: list[MetricName] | None = Query(default=None),
) -> DailyTrendResponse:
    _no_store(response)
    try:
        rows = daily_trends(
            db,
            auth.user,
            participant_id,
            start_date=start_date,
            end_date=end_date,
            study_id=study_id,
            metrics=tuple(metrics) if metrics else None,
        )
    except ResearchLimitError as error:
        raise _limit_error(error) from error
    return daily_response(rows)


@router.get(
    "/studies/{study_id}/participants/{participant_id}/coverage",
    response_model=list[MetricCoverageResponse],
)
def participant_coverage(
    study_id: uuid.UUID,
    participant_id: uuid.UUID,
    start_date: date,
    end_date: date,
    response: Response,
    db: DatabaseSession,
    auth: AuthContext = Depends(current_auth),
) -> list[MetricCoverageResponse]:
    _no_store(response)
    try:
        coverage = metric_coverage(
            db,
            auth.user,
            participant_id,
            start_date=start_date,
            end_date=end_date,
            study_id=study_id,
        )
    except ResearchLimitError as error:
        raise _limit_error(error) from error
    return [coverage_response(item) for item in coverage]


@router.get("/studies/{study_id}/cohort-coverage", response_model=list[CohortCoverageResponse])
def selected_cohort_coverage(
    study_id: uuid.UUID,
    start_date: date,
    end_date: date,
    response: Response,
    db: DatabaseSession,
    auth: AuthContext = Depends(current_auth),
    participant_ids: list[uuid.UUID] = Query(min_length=1, max_length=100),
) -> list[CohortCoverageResponse]:
    _no_store(response)
    try:
        results = cohort_coverage(
            db,
            auth.user,
            study_id,
            participant_ids=tuple(participant_ids),
            start_date=start_date,
            end_date=end_date,
        )
    except ResearchLimitError as error:
        raise _limit_error(error) from error
    return [
        CohortCoverageResponse(
            participant_id=item.participant_id,
            participant_code=item.participant_code,
            coverage=[coverage_response(coverage) for coverage in item.coverage],
        )
        for item in results
    ]


@router.get(
    "/studies/{study_id}/cohort-date-coverage",
    response_model=list[CohortDateCoverageResponse],
)
def selected_cohort_date_coverage(
    study_id: uuid.UUID,
    start_date: date,
    end_date: date,
    response: Response,
    db: DatabaseSession,
    auth: AuthContext = Depends(current_auth),
    participant_ids: list[uuid.UUID] = Query(min_length=1, max_length=100),
) -> list[CohortDateCoverageResponse]:
    _no_store(response)
    try:
        results = cohort_date_coverage(
            db,
            auth.user,
            study_id,
            participant_ids=tuple(participant_ids),
            start_date=start_date,
            end_date=end_date,
        )
    except ResearchLimitError as error:
        raise _limit_error(error) from error
    return [
        CohortDateCoverageResponse(
            participant_id=item.participant_id,
            participant_code=item.participant_code,
            rows=item.rows,
            availability_meaning=(
                "daily availability is a current stored record; raw detail only marks stored "
                "source-resolution partitions or canonical sleep sessions, not wear or adherence"
            ),
        )
        for item in results
    ]


@router.get(
    "/studies/{study_id}/cohort-available-range",
    response_model=CohortAvailableDateRangeResponse,
)
def selected_cohort_available_range(
    study_id: uuid.UUID,
    response: Response,
    db: DatabaseSession,
    auth: AuthContext = Depends(current_auth),
    participant_ids: list[uuid.UUID] | None = Query(default=None, max_length=100),
) -> CohortAvailableDateRangeResponse:
    _no_store(response)
    try:
        result = cohort_available_date_range(
            db,
            auth.user,
            study_id,
            participant_ids=tuple(participant_ids) if participant_ids is not None else None,
        )
    except ResearchLimitError as error:
        raise _limit_error(error) from error
    return CohortAvailableDateRangeResponse(
        **result.__dict__,
        time_basis="participant local calendar date",
        availability_meaning=(
            "current stored records, including canonical sleep sessions; this is not device wear "
            "or adherence"
        ),
    )


@router.get(
    "/studies/{study_id}/participants/{participant_id}/available-range",
    response_model=AvailableDateRangeResponse,
)
def participant_available_range(
    study_id: uuid.UUID,
    participant_id: uuid.UUID,
    response: Response,
    db: DatabaseSession,
    auth: AuthContext = Depends(current_auth),
) -> AvailableDateRangeResponse:
    _no_store(response)
    try:
        result = available_date_range(db, auth.user, participant_id, study_id=study_id)
    except ResearchLimitError as error:
        raise _limit_error(error) from error
    return date_range_response(result)


@router.get(
    "/studies/{study_id}/comparison",
    response_model=list[DescriptiveComparisonResponse],
)
def study_comparison(
    study_id: uuid.UUID,
    start_date: date,
    end_date: date,
    response: Response,
    db: DatabaseSession,
    auth: AuthContext = Depends(current_auth),
    participant_ids: list[uuid.UUID] = Query(min_length=1, max_length=100),
    metrics: list[MetricName] | None = Query(default=None),
) -> list[DescriptiveComparisonResponse]:
    _no_store(response)
    try:
        rows = descriptive_comparison(
            db,
            auth.user,
            study_id,
            participant_ids=tuple(participant_ids),
            start_date=start_date,
            end_date=end_date,
            metrics=tuple(metrics) if metrics else None,
        )
    except ResearchLimitError as error:
        raise _limit_error(error) from error
    return [comparison_response(item) for item in rows]


@router.get(
    "/studies/{study_id}/participants/{participant_id}/detail-dates",
    response_model=DetailDatesResponse,
)
def participant_detail_dates(
    study_id: uuid.UUID,
    participant_id: uuid.UUID,
    metric: MetricName,
    start_date: date,
    end_date: date,
    response: Response,
    db: DatabaseSession,
    auth: AuthContext = Depends(current_auth),
) -> DetailDatesResponse:
    _no_store(response)
    try:
        local_dates = available_raw_detail_dates(
            db,
            auth.user,
            participant_id,
            metric=metric,
            start_date=start_date,
            end_date=end_date,
            study_id=study_id,
        )
    except ResearchLimitError as error:
        raise _limit_error(error) from error
    return DetailDatesResponse(
        metric=metric,
        local_dates=local_dates,
        time_basis="participant local calendar date",
        observation_availability=(
            "only current stored raw partitions or canonical sleep sessions appear; daily-only "
            "history has none"
        ),
    )


@router.get(
    "/studies/{study_id}/participants/{participant_id}/intraday/steps",
    response_model=IntradayStepsResponse,
)
def participant_steps(
    study_id: uuid.UUID,
    participant_id: uuid.UUID,
    local_date: date,
    response: Response,
    request: Request,
    db: DatabaseSession,
    auth: AuthContext = Depends(current_auth),
) -> IntradayStepsResponse:
    _no_store(response)
    try:
        series = intraday_steps(
            db,
            PrivateStorage(request.app.state.settings.private_storage_root),
            auth.user,
            participant_id,
            local_date=local_date,
            study_id=study_id,
        )
    except ResearchLimitError as error:
        raise _limit_error(error) from error
    except StoragePathError as error:
        raise HTTPException(
            status_code=503,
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


@router.get(
    "/studies/{study_id}/participants/{participant_id}/intraday/heart-rate",
    response_model=IntradayHeartRateResponse,
)
def participant_heart_rate(
    study_id: uuid.UUID,
    participant_id: uuid.UUID,
    local_date: date,
    response: Response,
    request: Request,
    db: DatabaseSession,
    auth: AuthContext = Depends(current_auth),
) -> IntradayHeartRateResponse:
    _no_store(response)
    try:
        series = intraday_heart_rate(
            db,
            PrivateStorage(request.app.state.settings.private_storage_root),
            auth.user,
            participant_id,
            local_date=local_date,
            study_id=study_id,
        )
    except ResearchLimitError as error:
        raise _limit_error(error) from error
    except StoragePathError as error:
        raise HTTPException(
            status_code=503,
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


@router.get(
    "/studies/{study_id}/participants/{participant_id}/sleep",
    response_model=SleepSessionsResponse,
)
def participant_sleep(
    study_id: uuid.UUID,
    participant_id: uuid.UUID,
    start_date: date,
    end_date: date,
    response: Response,
    db: DatabaseSession,
    auth: AuthContext = Depends(current_auth),
) -> SleepSessionsResponse:
    _no_store(response)
    try:
        rows = sleep_sessions(
            db,
            auth.user,
            participant_id,
            start_date=start_date,
            end_date=end_date,
            study_id=study_id,
        )
    except ResearchLimitError as error:
        raise _limit_error(error) from error
    return sleep_response(rows)
