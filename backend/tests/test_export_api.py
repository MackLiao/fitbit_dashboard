from __future__ import annotations

from datetime import date

from app.exports import claim_next_export_job, create_export_job, process_claimed_export_job
from app.models import ExportResolution, JobStatus, MetricName
from app.publication import publish_demo_daily_summary
from app.storage import PrivateStorage

from .conftest import (
    PASSWORD,
    create_participant,
    create_study,
    create_user,
    grant_admin,
    grant_researcher,
    login,
)


def test_researcher_creates_lists_and_downloads_only_their_authorized_export(app, client) -> None:
    local_day = date(2025, 1, 1)
    with app.state.session_factory() as db:
        study = create_study(db, "EXPORTAPI")
        researcher = create_user(db, "researcher-export-api@example.test")
        patient = create_user(db, "patient-export-api@example.test")
        admin = create_user(db, "admin-export-api@example.test")
        grant_researcher(db, researcher, study)
        grant_admin(db, admin)
        participant, _ = create_participant(db, patient, study, code="P-EXPORTAPI")
        publish_demo_daily_summary(
            db, participant.id, MetricName.STEPS, local_day, value_integer=7, observed_count=1
        )
        participant_id = participant.id
        db.commit()

    researcher_headers = login(client, researcher.email, PASSWORD)
    created = client.post(
        f"/api/research/studies/{study.id}/exports",
        headers=researcher_headers,
        json={
            "participant_ids": [str(participant_id)],
            "start_date": local_day.isoformat(),
            "end_date": local_day.isoformat(),
            "measures": ["steps"],
            "resolution": "daily",
        },
    )
    assert created.status_code == 202, created.text
    export_id = created.json()["id"]
    assert "artifact_relative_path" not in created.text

    listing = client.get(f"/api/research/studies/{study.id}/exports", headers=researcher_headers)
    assert listing.status_code == 200, listing.text
    assert [item["id"] for item in listing.json()] == [export_id]

    with app.state.session_factory() as db:
        claim = claim_next_export_job(db)
        assert claim is not None
        db.commit()
    result = process_claimed_export_job(
        app.state.session_factory,
        PrivateStorage(app.state.settings.private_storage_root),
        claim,
    )
    assert result.status is not None

    download = client.get(f"/api/research/exports/{export_id}/download", headers=researcher_headers)
    assert download.status_code == 200, download.text
    assert download.headers["cache-control"] == "no-store"
    assert download.headers["content-type"].startswith("application/zip")

    client.post("/api/auth/logout", headers=researcher_headers)
    admin_headers = login(client, admin.email, PASSWORD)
    denied = client.get(f"/api/research/exports/{export_id}/download", headers=admin_headers)
    assert denied.status_code == 403
    admin_list = client.get("/api/admin/exports", headers=admin_headers)
    assert admin_list.status_code == 200, admin_list.text
    assert "artifact_relative_path" not in admin_list.text


def test_download_reports_missing_private_artifact_before_streaming(app, client) -> None:
    local_day = date(2025, 1, 2)
    with app.state.session_factory() as db:
        study = create_study(db, "MISSINGARTIFACT")
        researcher = create_user(db, "researcher-missing-artifact@example.test")
        patient = create_user(db, "patient-missing-artifact@example.test")
        grant_researcher(db, researcher, study)
        participant, _ = create_participant(db, patient, study, code="P-MISSING-ARTIFACT")
        job = create_export_job(
            db,
            researcher,
            study.id,
            participant_ids=(participant.id,),
            start_date=local_day,
            end_date=local_day,
            measures=(MetricName.STEPS,),
            resolution=ExportResolution.DAILY,
        )
        job.status = JobStatus.SUCCEEDED
        job.artifact_relative_path = "exports/not-present.zip"
        job.artifact_digest = "a" * 64
        job.artifact_size_bytes = 1
        export_id = job.id
        db.commit()

    headers = login(client, researcher.email, PASSWORD)
    response = client.get(f"/api/research/exports/{export_id}/download", headers=headers)
    assert response.status_code == 503
    assert response.headers["cache-control"] == "no-store"
