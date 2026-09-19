"""Safe, shared job receipt serialization for patient and administrator routes."""

from app.models import IngestionJob
from app.schemas import JobReceipt


def job_receipt(job: IngestionJob) -> JobReceipt:
    """Return only durable state that is safe to disclose without data-source metadata."""

    counts = {key: value for key, value in job.result_counts.items() if type(value) is int}
    return JobReceipt(
        id=job.id,
        kind=job.kind,
        status=job.status,
        attempt_count=job.attempt_count,
        max_attempts=job.max_attempts,
        created_at=job.created_at,
        completed_at=job.completed_at,
        failure_code=job.failure_code,
        failure_detail=job.failure_detail,
        result_counts=counts,
    )
