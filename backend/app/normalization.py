"""Typed normalized observations shared by archive and provider adapters.

These objects deliberately retain the observed instant and original offset.  They
are application-internal; source keys and provenance never leave the patient or
researcher API responses directly.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

QUALITY_CONFLICT = 1
InputLineage = tuple[tuple[str, str | None], ...]
# A bounded physical interval keeps current-overlap reconciliation bounded even
# across the documented +/-18 hour original-offset range.
MAX_INTERVAL_DURATION = timedelta(hours=36)


@dataclass(frozen=True)
class StepInterval:
    start_time_utc: datetime
    end_time_utc: datetime
    start_offset_seconds: int
    end_offset_seconds: int
    local_date: date
    count: int
    source_key: str
    source_revision: int
    source_origin: str
    lineage: tuple[str, ...] = ()
    input_lineage: InputLineage = ()
    quality_flags: int = 0


@dataclass(frozen=True)
class HeartRateSample:
    sample_time_utc: datetime
    offset_seconds: int
    local_date: date
    beats_per_minute: int
    source_key: str
    source_revision: int
    source_origin: str
    lineage: tuple[str, ...] = ()
    input_lineage: InputLineage = ()
    quality_flags: int = 0


@dataclass(frozen=True)
class SleepStage:
    start_time_utc: datetime
    end_time_utc: datetime
    start_offset_seconds: int
    end_offset_seconds: int
    stage_type: str


@dataclass(frozen=True)
class SleepSession:
    start_time_utc: datetime
    end_time_utc: datetime
    start_offset_seconds: int
    end_offset_seconds: int
    end_local_date: date
    sleep_type: str
    processed: bool
    stages_status: str
    source_key: str
    source_revision: int
    source_origin: str
    stages: tuple[SleepStage, ...] = ()
    summary: dict[str, int] | None = None
    lineage: tuple[str, ...] = ()
    input_lineage: InputLineage = ()
    quality_flags: int = 0


@dataclass(frozen=True)
class NormalizedContribution:
    """A fully parsed contribution ready for validation and publication."""

    source_label: str
    steps: tuple[StepInterval, ...] = ()
    heart_rate: tuple[HeartRateSample, ...] = ()
    sleep_sessions: tuple[SleepSession, ...] = ()
    parser_version: str = "fitbit-research-export/v1"
    metadata: dict[str, str] = field(default_factory=dict)
