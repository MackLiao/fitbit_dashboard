"""Bounded Google collection with durable backfill and transactional snapshots."""

from __future__ import annotations

import json
from datetime import UTC, date, datetime, timedelta

import httpx
from sqlalchemy import or_, select

from app.config import Settings
from app.google_connection import (
    SCOPE_BY_METRIC,
    GoogleConnectionError,
    decrypt_secret,
    encrypt_secret,
    refresh_access,
)
from app.google_probe import _suppress_sensitive_transport_logging
from app.jobs import create_source_sync_job, heartbeat_claim, verify_claim
from app.models import (
    ContributionKind,
    GoogleGrant,
    IngestionJob,
    JobStatus,
    ProvenanceKind,
    RawContribution,
    SourceConnection,
    SourceConnectionStatus,
    SourceProvider,
)
from app.normalization import NormalizedContribution
from app.providers import (
    GoogleHealthV4Adapter,
    ProviderProtocolError,
    ProviderUnavailableError,
    build_google_health_filter,
    map_google_heart_rate,
    map_google_sleep,
    map_google_steps,
)
from app.publication import (
    PublicationAuthorizationError,
    SourceSnapshot,
    assert_collection_authorized,
    publish_contribution,
)

STREAMS = {
    "steps": ("steps", map_google_steps),
    "heart_rate": ("heart-rate", map_google_heart_rate),
    "sleep": ("sleep", map_google_sleep),
}


def sync_windows(history_day: date, *, now: datetime):
    days = list(dict.fromkeys([now.date(), history_day]))
    return tuple(
        (
            datetime.combine(day, datetime.min.time(), tzinfo=UTC),
            datetime.combine(day + timedelta(days=1), datetime.min.time(), tzinfo=UTC),
        )
        for day in days
    )


def _locked_source(db, claim, *, generation=None):
    job = verify_claim(db, claim)
    assert_collection_authorized(db, job.participant_id, real=True)
    source = db.scalar(
        select(SourceConnection)
        .where(
            SourceConnection.id == job.source_connection_id,
        )
        .execution_options(populate_existing=True)
        .with_for_update()
    )
    if (
        not source
        or source.provider != SourceProvider.GOOGLE_HEALTH
        or source.status != SourceConnectionStatus.ACTIVE
    ):
        raise PublicationAuthorizationError("Google collection is disconnected.")
    if generation is not None and source.generation != generation:
        raise PublicationAuthorizationError("Google connection changed during collection.")
    return job, source


def process_google_sync(session_factory, storage, claim, settings: Settings):
    if not settings.google_health_enabled or settings.demo_mode:
        raise ProviderUnavailableError("Google collection is disabled.")
    now = datetime.now(UTC)
    with session_factory.begin() as db:
        job, source = _locked_source(db, claim)
        grant = db.scalar(
            select(GoogleGrant).where(GoogleGrant.source_id == source.id).with_for_update()
        )
        if not grant or grant.client_id != settings.google_oauth_client_id:
            raise GoogleConnectionError("Google connection needs authorization.")
        # Serialize refresh and persist any rotated refresh token before a second
        # worker can use it. The token request has a hard 20-second timeout.
        access_token, rotated = refresh_access(
            settings, decrypt_secret(settings, str(source.id), grant.encrypted_refresh_token)
        )
        grant.encrypted_refresh_token = encrypt_secret(settings, str(source.id), rotated)
        generation, source_id = source.generation, source.id
        metrics = frozenset(
            metric for metric, scope in SCOPE_BY_METRIC.items() if scope in grant.scopes
        )
        if not metrics:
            raise GoogleConnectionError("No measurement access was granted.")
        history_day = min(grant.history_next, now.date() - timedelta(days=1))
        windows = sync_windows(history_day, now=now)
        heartbeat_claim(db, claim)

    def before_page():
        with session_factory.begin() as db:
            _locked_source(db, claim, generation=generation)
            heartbeat_claim(db, claim)

    def check_access(response):
        if response.status_code in {401, 403}:
            raise GoogleConnectionError("Google access needs authorization.")

    adapter = GoogleHealthV4Adapter(enabled=True, before_page=before_page)
    rows = {metric: [] for metric in STREAMS}
    raw_windows = []
    # No response body, identity, Authorization header or token enters logs.
    with (
        _suppress_sensitive_transport_logging(),
        httpx.Client(
            headers={"Authorization": f"Bearer {access_token}"},
            timeout=20,
            follow_redirects=False,
            trust_env=False,
            event_hooks={"response": [check_access]},
        ) as client,
    ):
        for start, end in windows:
            captured = {"start": start.isoformat(), "end": end.isoformat(), "streams": {}}
            for metric in sorted(metrics):
                data_type, mapper = STREAMS[metric]
                points = adapter.reconcile_data_points(
                    client,
                    data_type,
                    filter_expression=build_google_health_filter(data_type, start, end),
                )
                mapped = [mapper(point, source_origin="google-wearables") for point in points]
                field = {
                    "steps": "start_time_utc",
                    "heart_rate": "sample_time_utc",
                    "sleep": "end_time_utc",
                }[metric]
                if any(not start <= getattr(row, field) < end for row in mapped):
                    raise ProviderProtocolError(
                        "Google returned a record outside the requested day."
                    )
                rows[metric].extend(mapped)
                captured["streams"][metric] = points
            raw_windows.append(captured)
    contribution = NormalizedContribution(
        source_label="Google Fitbit",
        parser_version="google-health-v4/snapshot-v1",
        steps=tuple(rows["steps"]),
        heart_rate=tuple(rows["heart_rate"]),
        sleep_sessions=tuple(rows["sleep"]),
    )
    payload = json.dumps(
        {
            "version": "google-health-v4/snapshot-v1",
            "job": str(claim.job_id),
            "generation": str(generation),
            "windows": raw_windows,
        },
        default=str,
    ).encode()
    if len(payload) > 64 * 1024 * 1024:
        raise ProviderProtocolError("Google snapshot exceeds the supported size.")
    before_page()
    stored = storage.write_raw(payload, suffix=".json")
    with session_factory.begin() as db:
        job, source = _locked_source(db, claim, generation=generation)
        grant = db.get(GoogleGrant, source_id)
        if not grant:
            raise PublicationAuthorizationError("Google grant was disconnected.")
        raw = db.scalar(
            select(RawContribution).where(
                RawContribution.participant_id == job.participant_id,
                RawContribution.kind == ContributionKind.SOURCE_SYNC,
                RawContribution.content_digest == stored.content_digest,
            )
        )
        if not raw:
            raw = RawContribution(
                participant_id=job.participant_id,
                source_connection_id=source.id,
                kind=ContributionKind.SOURCE_SYNC,
                content_digest=stored.content_digest,
                relative_path=stored.relative_path,
                source_label=contribution.source_label,
                parser_version=contribution.parser_version,
                is_synthetic=False,
                record_count=sum(len(items) for items in rows.values()),
            )
            db.add(raw)
            db.flush()
        job.raw_contribution_id = raw.id
        publish_contribution(
            db,
            storage,
            claim,
            contribution,
            provenance=ProvenanceKind.GOOGLE_HEALTH,
            snapshot=SourceSnapshot(generation, windows, metrics),
        )
        grant.history_next = history_day - timedelta(days=1)
        if grant.history_next < grant.history_start:
            grant.backfill_complete = True
            grant.history_next = now.date() - timedelta(days=1)
        # Fast initial backfill; later rounds revisit historical deletions and
        # corrections while continuing to refresh today's available readings.
        source.next_sync_at = datetime.now(UTC) + (
            timedelta(minutes=settings.google_sync_interval_minutes)
            if grant.backfill_complete
            else timedelta(seconds=5)
        )
        job.result_counts = {
            **job.result_counts,
            "records": raw.record_count,
            "windows": len(windows),
        }


def schedule_due_google_sources(session_factory, settings: Settings, *, now=None, limit=100):
    if not settings.google_health_enabled or settings.demo_mode:
        return 0
    now = now or datetime.now(UTC)
    queued = 0
    with session_factory() as db:
        candidates = list(
            db.execute(
                select(SourceConnection.id, SourceConnection.participant_id)
                .where(
                    SourceConnection.provider == SourceProvider.GOOGLE_HEALTH,
                    SourceConnection.status == SourceConnectionStatus.ACTIVE,
                    or_(
                        SourceConnection.next_sync_at.is_(None),
                        SourceConnection.next_sync_at <= now,
                    ),
                )
                .order_by(SourceConnection.next_sync_at.nullsfirst(), SourceConnection.id)
                .limit(limit)
            )
        )
    # Release one participant's locks before moving to the next. A concurrent
    # worker may already hold that next participant while waiting for a shared
    # study row; keeping both scopes in one scheduler transaction would deadlock.
    for source_id, participant_id in candidates:
        with session_factory.begin() as db:
            authorized = True
            try:
                assert_collection_authorized(db, participant_id, real=True)
            except PublicationAuthorizationError:
                authorized = False
            source = db.scalar(
                select(SourceConnection)
                .where(SourceConnection.id == source_id)
                .execution_options(populate_existing=True)
                .with_for_update(skip_locked=True)
            )
            if (
                not source
                or source.status != SourceConnectionStatus.ACTIVE
                or (source.next_sync_at is not None and source.next_sync_at > now)
            ):
                continue
            if authorized:
                existing = db.scalar(
                    select(IngestionJob.id).where(
                        IngestionJob.source_connection_id == source.id,
                        IngestionJob.status.in_([JobStatus.QUEUED, JobStatus.RUNNING]),
                    )
                )
                if existing is None:
                    create_source_sync_job(db, participant_id, source.id)
                    queued += 1
            else:
                source.last_error_code = "collection_not_authorized"
            source.next_sync_at = now + timedelta(minutes=settings.google_sync_interval_minutes)
    return queued
