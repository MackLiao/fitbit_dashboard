from __future__ import annotations

from app import cli
from app.config import Settings
from app.ingestion import parse_synthetic_archive
from app.models import JobStatus
from app.worker import WorkerResult


def _demo_settings() -> Settings:
    return Settings(
        app_env="test",
        demo_mode=True,
        database_url="postgresql+psycopg://fieldwork@127.0.0.1:5432/fitbit_test_cli",
        allowed_origins=["http://testserver"],
        public_web_origin="http://testserver",
        cookie_secure=False,
    )


def test_cli_dispatches_separate_worker_once_drain_and_loop(monkeypatch, capsys) -> None:
    settings = _demo_settings()
    monkeypatch.setattr(cli, "get_settings", lambda: settings)
    calls: list[tuple[str, object]] = []

    def once(received_settings, *, schedule_sources=True):
        calls.append(("once", (received_settings, schedule_sources)))
        return WorkerResult(job_id=__import__("uuid").uuid4(), status=JobStatus.SUCCEEDED)

    monkeypatch.setattr(cli, "run_worker_once", once)
    monkeypatch.setattr(
        cli,
        "run_worker_drain",
        lambda received_settings, *, max_jobs: (
            calls.append(("drain", (received_settings, max_jobs))) or 2
        ),
    )
    monkeypatch.setattr(
        cli,
        "run_worker_loop",
        lambda received_settings, *, poll_seconds: calls.append(
            ("loop", (received_settings, poll_seconds))
        ),
    )

    assert cli.main(["worker", "once", "--no-schedule-sources"]) == 0
    assert cli.main(["worker", "drain", "--max-jobs", "2"]) == 0
    assert cli.main(["worker", "loop", "--poll-seconds", "0.25"]) == 0
    assert [name for name, _ in calls] == ["once", "drain", "loop"]
    assert calls[0][1][1] is False
    assert calls[1][1][1] == 2
    assert calls[2][1][1] == 0.25
    assert "succeeded" in capsys.readouterr().out


def test_cli_generates_the_documented_sample_only_in_explicit_demo_mode(tmp_path) -> None:
    target = tmp_path / "sample.zip"
    cli.generate_sample_archive(_demo_settings(), output=target, seed="cli-test")
    assert target.exists()
    assert parse_synthetic_archive(target.read_bytes()).source_label == "fieldwork-sample"

    non_demo = _demo_settings().model_copy(update={"demo_mode": False})
    try:
        cli.generate_sample_archive(non_demo, output=tmp_path / "forbidden.zip", seed="x")
    except ValueError as error:
        assert "DEMO_MODE" in str(error)
    else:
        raise AssertionError("synthetic archive generation must require explicit demo mode")
