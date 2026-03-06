"""Database backup service (replaces run_database_backup.py)."""

import subprocess
import tempfile
from datetime import datetime
from pathlib import Path

import structlog

from app.config import settings

logger = structlog.get_logger()


async def run_backup() -> None:
    """Run mongodump and upload to S3."""
    if not settings.aws_s3_bucket:
        logger.warning("backup_skipped", reason="No S3 bucket configured")
        return

    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")

    with tempfile.TemporaryDirectory() as tmpdir:
        dump_path = Path(tmpdir) / f"backup_{timestamp}"

        # Run mongodump
        cmd = [
            "mongodump",
            "--uri", settings.mongodb_url,
            "--out", str(dump_path),
        ]

        try:
            result = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
            if result.returncode != 0:
                logger.error("mongodump_failed", stderr=result.stderr)
                return
            logger.info("mongodump_success", path=str(dump_path))
        except (subprocess.TimeoutExpired, FileNotFoundError) as e:
            logger.error("mongodump_error", error=str(e))
            return

        # Upload to S3
        try:
            import boto3

            s3 = boto3.client(
                "s3",
                aws_access_key_id=settings.aws_access_key_id or None,
                aws_secret_access_key=settings.aws_secret_access_key or None,
                region_name=settings.aws_region,
            )

            # Create tar archive
            archive_name = f"fitbit_backup_{timestamp}.tar.gz"
            archive_path = Path(tmpdir) / archive_name
            subprocess.run(
                ["tar", "-czf", str(archive_path), "-C", str(tmpdir), dump_path.name],
                check=True,
            )

            s3.upload_file(
                str(archive_path),
                settings.aws_s3_bucket,
                f"backups/{archive_name}",
            )
            logger.info("backup_uploaded", bucket=settings.aws_s3_bucket, key=archive_name)

        except Exception:
            logger.exception("s3_upload_failed")
