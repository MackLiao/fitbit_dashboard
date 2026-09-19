from __future__ import annotations

from datetime import UTC, date, datetime

from app.models import EnrollmentStatus, MetricName
from app.publication import publish_demo_daily_summary

from .conftest import (
    PASSWORD,
    create_participant,
    create_study,
    create_user,
    grant_admin,
    grant_researcher,
    login,
)


def test_research_and_patient_daily_routes_are_no_store_and_enforce_scope(app, client) -> None:
    local_day = date(2025, 1, 2)
    with app.state.session_factory() as db:
        study = create_study(db, "APIQUERY")
        researcher = create_user(db, "researcher-api-query@example.test")
        patient = create_user(db, "patient-api-query@example.test")
        admin = create_user(db, "admin-api-query@example.test")
        grant_researcher(db, researcher, study)
        grant_admin(db, admin)
        participant, enrollment = create_participant(db, patient, study, code="P-APIQUERY")
        publish_demo_daily_summary(
            db,
            participant.id,
            MetricName.STEPS,
            local_day,
            value_integer=0,
            observed_count=1,
        )
        participant_id = participant.id
        enrollment_id = enrollment.id
        db.commit()

    headers = login(client, researcher.email, PASSWORD)
    studies = client.get("/api/research/studies", headers=headers)
    assert studies.status_code == 200, studies.text
    assert studies.json() == [{"id": str(study.id), "code": "APIQUERY"}]
    daily = client.get(
        f"/api/research/studies/{study.id}/participants/{participant_id}/daily",
        headers=headers,
        params={"start_date": local_day.isoformat(), "end_date": local_day.isoformat()},
    )
    assert daily.status_code == 200, daily.text
    assert daily.headers["cache-control"] == "no-store"
    payload = daily.json()
    assert payload["time_basis"] == "participant local calendar date"
    expected_missing = "missing dates are absent; recorded zero remains a value"
    assert payload["missing_convention"] == expected_missing
    assert payload["rows"][0]["value_integer"] == 0
    assert "relative_path" not in daily.text
    cohort_range = client.get(
        f"/api/research/studies/{study.id}/cohort-available-range",
        headers=headers,
        params=[("participant_ids", str(participant_id))],
    )
    assert cohort_range.status_code == 200, cohort_range.text
    assert cohort_range.headers["cache-control"] == "no-store"
    assert cohort_range.json()["participant_count"] == 1
    assert cohort_range.json()["daily_first_date"] == local_day.isoformat()
    date_coverage = client.get(
        f"/api/research/studies/{study.id}/cohort-date-coverage",
        headers=headers,
        params={
            "participant_ids": str(participant_id),
            "start_date": local_day.isoformat(),
            "end_date": local_day.isoformat(),
        },
    )
    assert date_coverage.status_code == 200, date_coverage.text
    assert "raw_detail_session_count" in date_coverage.json()[0]["rows"][0]

    client.post("/api/auth/logout", headers=headers)
    admin_headers = login(client, admin.email, PASSWORD)
    denied = client.get(
        f"/api/research/studies/{study.id}/participants/{participant_id}/daily",
        headers=admin_headers,
        params={"start_date": local_day.isoformat(), "end_date": local_day.isoformat()},
    )
    assert denied.status_code == 403

    with app.state.session_factory() as db:
        current = db.get(type(enrollment), enrollment_id)
        assert current is not None
        current.status = EnrollmentStatus.WITHDRAWN
        current.withdrawn_at = datetime.now(UTC)
        db.commit()

    client.post("/api/auth/logout", headers=admin_headers)
    patient_headers = login(client, patient.email, PASSWORD)
    own_daily = client.get(
        "/api/patient/data/daily",
        headers=patient_headers,
        params={"start_date": local_day.isoformat(), "end_date": local_day.isoformat()},
    )
    assert own_daily.status_code == 200, own_daily.text
    assert own_daily.headers["cache-control"] == "no-store"
    own_range = client.get("/api/patient/data/available-range", headers=patient_headers)
    assert own_range.status_code == 200, own_range.text
    assert own_range.headers["cache-control"] == "no-store"


def test_research_and_patient_comparison_expose_calculation_input_metadata(app, client) -> None:
    local_day = date(2025, 2, 3)
    with app.state.session_factory() as db:
        study = create_study(db, "APICOMPARISON")
        researcher = create_user(db, "researcher-api-comparison@example.test")
        patient = create_user(db, "patient-api-comparison@example.test")
        grant_researcher(db, researcher, study)
        participant, _ = create_participant(db, patient, study, code="P-APICOMPARISON")
        publish_demo_daily_summary(
            db,
            participant.id,
            MetricName.STEPS,
            local_day,
            value_integer=12,
            observed_count=1,
        )
        db.commit()

    params = {
        "start_date": local_day.isoformat(),
        "end_date": local_day.isoformat(),
        "metrics": MetricName.STEPS.value,
    }
    researcher_headers = login(client, researcher.email, PASSWORD)
    researcher_response = client.get(
        f"/api/research/studies/{study.id}/comparison",
        headers=researcher_headers,
        params={**params, "participant_ids": str(participant.id)},
    )
    assert researcher_response.status_code == 200, researcher_response.text
    assert researcher_response.headers["cache-control"] == "no-store"

    client.post("/api/auth/logout", headers=researcher_headers)
    patient_headers = login(client, patient.email, PASSWORD)
    patient_response = client.get(
        "/api/patient/data/comparison",
        headers=patient_headers,
        params=params,
    )
    assert patient_response.status_code == 200, patient_response.text
    assert patient_response.headers["cache-control"] == "no-store"

    for response in (researcher_response, patient_response):
        row = response.json()[0]
        assert row["units"] == "steps"
        assert row["time_basis"] == "participant local calendar date"
        assert row["provenance"] == ["demo_summary"]
        assert row["synthetic_status"] == "synthetic"
        assert "available daily records" in row["observation_availability"]
        assert "value_days" in row["missing_convention"]
