"""One isolated, API-first Stage 5 acceptance path against PostgreSQL.

The test deliberately uses a disposable pytest schema.  Its withdrawal is
irreversible within that schema only and never changes the shared demo data.
"""

from __future__ import annotations

import json
import zipfile
from datetime import UTC, date, datetime
from io import BytesIO

from fastapi.testclient import TestClient
from sqlalchemy import select

from app.demo import seed_demo
from app.exports import claim_next_export_job, process_claimed_export_job
from app.jobs import claim_next_job
from app.models import JobStatus, Participant, Study, User
from app.storage import PrivateStorage
from app.worker import process_claimed_job

from .conftest import ORIGIN, login


def _demo_settings(app, storage_root):
    return app.state.settings.model_copy(
        update={"demo_mode": True, "private_storage_root": storage_root}
    )


def test_stage5_boundary_acceptance(demo_app, tmp_path) -> None:
    """Exercise upload, worker, research/export, revocation, and invitation routes."""

    storage_root = tmp_path / "stage5-private"
    demo_app.state.settings.private_storage_root = storage_root
    seed_demo(_demo_settings(demo_app, storage_root), participant_count=2, raw_participant_count=1)
    storage = PrivateStorage(storage_root)

    with demo_app.state.session_factory() as db:
        study = db.scalar(select(Study).where(Study.code == "DEMO"))
        patient = db.scalar(select(User).where(User.email == "patient@example.test"))
        assert study is not None and patient is not None
        participant = db.scalar(select(Participant).where(Participant.user_id == patient.id))
        assert participant is not None
        study_id = study.id
        participant_id = participant.id

    with (
        TestClient(demo_app) as patient_client,
        TestClient(demo_app) as researcher_client,
        TestClient(demo_app) as admin_client,
        TestClient(demo_app) as invitee_client,
    ):
        patient_headers = login(
            patient_client, "patient@example.test", password="fieldwork-demo-only"
        )
        sample = patient_client.get("/api/patient/contributions/sample")
        assert sample.status_code == 200
        upload = patient_client.post(
            "/api/patient/contributions/upload",
            headers=patient_headers,
            files={"file": ("stage5-sample.zip", sample.content, "application/zip")},
        )
        assert upload.status_code == 202, upload.text
        with demo_app.state.session_factory() as db:
            import_claim = claim_next_job(db, now=datetime.now(UTC))
            assert import_claim is not None and str(import_claim.job_id) == upload.json()["id"]
            db.commit()
        assert (
            process_claimed_job(
                demo_app.state.session_factory, storage, import_claim, allow_mock=True
            ).status
            == JobStatus.SUCCEEDED
        )

        researcher_headers = login(
            researcher_client, "researcher@example.test", password="fieldwork-demo-only"
        )
        research_daily = researcher_client.get(
            f"/api/research/studies/{study_id}/participants/{participant_id}/daily",
            headers=researcher_headers,
            params={
                "start_date": date(2026, 3, 9).isoformat(),
                "end_date": date(2026, 3, 9).isoformat(),
                "metrics": "steps",
            },
        )
        assert research_daily.status_code == 200, research_daily.text
        assert research_daily.json()["rows"][0]["local_date"] == "2026-03-09"

        requested_export = researcher_client.post(
            f"/api/research/studies/{study_id}/exports",
            headers=researcher_headers,
            json={
                "participant_ids": [str(participant_id)],
                "start_date": "2026-03-09",
                "end_date": "2026-03-09",
                "measures": ["steps"],
                "resolution": "daily",
            },
        )
        assert requested_export.status_code == 202, requested_export.text
        export_id = requested_export.json()["id"]
        with demo_app.state.session_factory() as db:
            export_claim = claim_next_export_job(db)
            assert export_claim is not None and str(export_claim.job_id) == export_id
            db.commit()
        assert (
            process_claimed_export_job(demo_app.state.session_factory, storage, export_claim).status
            == JobStatus.SUCCEEDED
        )
        download = researcher_client.get(
            f"/api/research/exports/{export_id}/download", headers=researcher_headers
        )
        assert download.status_code == 200, download.text
        with zipfile.ZipFile(BytesIO(download.content)) as archive:
            manifest = json.loads(archive.read("manifest.json"))
            assert manifest["requested_inclusive_local_dates"] == {
                "end_date": "2026-03-09",
                "start_date": "2026-03-09",
            }
            assert "daily.csv" in archive.namelist()

        connected = patient_client.post(
            "/api/patient/sources/mock/connect", headers=patient_headers
        )
        assert connected.status_code == 202, connected.text
        source_id = connected.json()["source"]["id"]
        disconnected = patient_client.post(
            f"/api/patient/sources/{source_id}/disconnect", headers=patient_headers
        )
        assert disconnected.status_code == 200, disconnected.text
        denied_sync = patient_client.post(
            f"/api/patient/sources/{source_id}/sync", headers=patient_headers
        )
        assert denied_sync.status_code == 409

        participation = patient_client.get("/api/patient/participation", headers=patient_headers)
        assert participation.status_code == 200, participation.text
        withdrawn = patient_client.post(
            f"/api/patient/enrollments/{participation.json()[0]['enrollment_id']}/withdraw",
            headers=patient_headers,
        )
        assert withdrawn.status_code == 200, withdrawn.text
        assert withdrawn.json()["status"] == "withdrawn"
        assert (
            researcher_client.get(
                f"/api/research/studies/{study_id}/participants/{participant_id}/daily",
                headers=researcher_headers,
                params={"start_date": "2026-03-09", "end_date": "2026-03-09", "metrics": "steps"},
            ).status_code
            == 403
        )
        assert (
            researcher_client.get(
                f"/api/research/exports/{export_id}/download", headers=researcher_headers
            ).status_code
            == 403
        )

        admin_headers = login(admin_client, "admin@example.test", password="fieldwork-demo-only")
        invitation = admin_client.post(
            "/api/admin/invitations",
            headers=admin_headers,
            json={
                "email": "stage5-invited@example.test",
                "role": "patient",
                "study_id": str(study_id),
            },
        )
        assert invitation.status_code == 201, invitation.text
        accepted = invitee_client.post(
            "/api/invitations/accept",
            headers={"Origin": ORIGIN},
            json={"token": invitation.json()["token"], "password": "stage5-invited-password"},
        )
        assert accepted.status_code == 201, accepted.text
        assert accepted.json()["account_created"] is True
        assert accepted.json()["participant_code"].startswith("P-")
