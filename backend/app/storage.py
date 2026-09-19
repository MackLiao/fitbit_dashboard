"""Private, portable storage for raw contributions and immutable Parquet partitions."""

from __future__ import annotations

import hashlib
import json
import os
import re
import uuid
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass
from datetime import date
from pathlib import Path, PurePosixPath
from typing import BinaryIO, Literal

import pyarrow as pa
import pyarrow.parquet as pq

from app.normalization import HeartRateSample, StepInterval

MetricName = Literal["steps", "heart_rate"]
_SOURCE_SNAPSHOT_ROW_GROUP_SIZE = 1024


class StoragePathError(ValueError):
    """Raised when an application-private path is malformed or escapes its root."""


@dataclass(frozen=True)
class StoredFile:
    relative_path: str
    content_digest: str


@dataclass(frozen=True)
class StoredPartition(StoredFile):
    row_count: int


@dataclass(frozen=True)
class StoredArtifact(StoredFile):
    byte_size: int


_SAFE_SUFFIX = re.compile(r"^\.[a-z0-9]{1,12}$")
_STEPS_SCHEMA = pa.schema(
    [
        pa.field("start_time_utc", pa.timestamp("us", tz="UTC"), nullable=False),
        pa.field("end_time_utc", pa.timestamp("us", tz="UTC"), nullable=False),
        pa.field("start_offset_seconds", pa.int32(), nullable=False),
        pa.field("end_offset_seconds", pa.int32(), nullable=False),
        pa.field("local_date", pa.date32(), nullable=False),
        pa.field("count", pa.int64(), nullable=False),
        pa.field("source_key", pa.string(), nullable=False),
        pa.field("source_revision", pa.int64(), nullable=False),
        pa.field("source_origin", pa.string(), nullable=False),
        pa.field("lineage_json", pa.string(), nullable=False),
        pa.field("input_lineage_json", pa.string(), nullable=False),
        pa.field("quality_flags", pa.int32(), nullable=False),
    ]
)
_HEART_RATE_SCHEMA = pa.schema(
    [
        pa.field("sample_time_utc", pa.timestamp("us", tz="UTC"), nullable=False),
        pa.field("offset_seconds", pa.int32(), nullable=False),
        pa.field("local_date", pa.date32(), nullable=False),
        pa.field("beats_per_minute", pa.int64(), nullable=False),
        pa.field("source_key", pa.string(), nullable=False),
        pa.field("source_revision", pa.int64(), nullable=False),
        pa.field("source_origin", pa.string(), nullable=False),
        pa.field("lineage_json", pa.string(), nullable=False),
        pa.field("input_lineage_json", pa.string(), nullable=False),
        pa.field("quality_flags", pa.int32(), nullable=False),
    ]
)


class PrivateStorage:
    """Stores only server-generated relative paths beneath a configured private root."""

    def __init__(self, root: str | Path):
        self.root = Path(root).expanduser().resolve()

    def _ensure_root(self) -> None:
        """Create only application-owned storage directories with private modes.

        The configured root may already be administered by an operator.  We leave
        that directory (and its ancestors) alone, but every directory this class
        creates is explicitly 0700 even if the process umask is permissive.
        """

        if self.root.exists():
            if not self.root.is_dir():
                raise StoragePathError("private storage root is not a directory")
            return
        missing: list[Path] = []
        ancestor = self.root
        while not ancestor.exists():
            missing.append(ancestor)
            ancestor = ancestor.parent
        if not ancestor.is_dir():
            raise StoragePathError("private storage root has a non-directory ancestor")
        for directory in reversed(missing):
            try:
                os.mkdir(directory, 0o700)
            except FileExistsError as error:
                if not directory.is_dir():
                    raise StoragePathError("private storage root is not a directory") from error
            else:
                os.chmod(directory, 0o700)

    def _ensure_parent(self, target: Path) -> None:
        self._ensure_root()
        try:
            relative = target.parent.relative_to(self.root)
        except ValueError as error:  # Defensive: _path_for should already prevent this.
            raise StoragePathError("storage paths must remain below the private root") from error
        current = self.root
        for part in relative.parts:
            current = current / part
            if current.exists():
                if not current.is_dir():
                    raise StoragePathError("private storage parent is not a directory")
                continue
            try:
                os.mkdir(current, 0o700)
            except FileExistsError as error:
                if not current.is_dir():
                    raise StoragePathError("private storage parent is not a directory") from error
            else:
                os.chmod(current, 0o700)

    @staticmethod
    def _create_private_file(path: Path) -> None:
        descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        try:
            os.fchmod(descriptor, 0o600)
        finally:
            os.close(descriptor)

    def _path_for(self, relative_path: str) -> Path:
        relative = PurePosixPath(relative_path)
        if (
            not relative_path
            or "\\" in relative_path
            or relative.is_absolute()
            or any(part in {"", ".", ".."} for part in relative.parts)
        ):
            raise StoragePathError("storage paths must be safe relative paths")
        target = (self.root / Path(*relative.parts)).resolve()
        if not target.is_relative_to(self.root):
            raise StoragePathError("storage paths must remain below the private root")
        return target

    def _write_atomic(self, relative_path: str, payload: bytes) -> StoredFile:
        target = self._path_for(relative_path)
        self._ensure_parent(target)
        temporary = target.with_name(f".{target.name}.{uuid.uuid4().hex}.tmp")
        try:
            self._create_private_file(temporary)
            with temporary.open("wb") as handle:
                handle.write(payload)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary, target)
        finally:
            if temporary.exists():
                temporary.unlink()
        return StoredFile(
            relative_path=relative_path,
            content_digest=hashlib.sha256(payload).hexdigest(),
        )

    def write_raw(self, payload: bytes, *, suffix: str) -> StoredFile:
        """Write an opaque raw archive/response under a generated raw path."""

        if not _SAFE_SUFFIX.fullmatch(suffix):
            raise StoragePathError("raw file suffix is invalid")
        relative = f"raw/{uuid.uuid4()}{suffix}"
        return self._write_atomic(relative, payload)

    def write_export(self, payload: bytes, *, suffix: str) -> StoredFile:
        """Reserve the same private, portable boundary for future export artifacts."""

        if not _SAFE_SUFFIX.fullmatch(suffix):
            raise StoragePathError("export file suffix is invalid")
        return self._write_atomic(f"exports/{uuid.uuid4()}{suffix}", payload)

    def write_export_stream(
        self,
        writer: Callable[[object], None],
        *,
        suffix: str = ".zip",
    ) -> StoredArtifact:
        """Write a private export incrementally without retaining the ZIP in memory.

        The callback receives a binary file object positioned at a new private
        temporary path.  The completed artifact is atomically published only
        after the callback returns successfully.
        """

        if not _SAFE_SUFFIX.fullmatch(suffix):
            raise StoragePathError("export file suffix is invalid")
        relative = f"exports/{uuid.uuid4()}{suffix}"
        target = self._path_for(relative)
        self._ensure_parent(target)
        temporary = target.with_name(f".{target.name}.{uuid.uuid4().hex}.tmp")
        try:
            self._create_private_file(temporary)
            with temporary.open("wb") as handle:
                writer(handle)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary, target)
        finally:
            if temporary.exists():
                temporary.unlink()
        return StoredArtifact(
            relative_path=relative,
            content_digest=self._digest_path(target),
            byte_size=target.stat().st_size,
        )

    def read_bytes(self, relative_path: str) -> bytes:
        path = self._path_for(relative_path)
        try:
            return path.read_bytes()
        except FileNotFoundError as error:
            raise StoragePathError("private storage object is unavailable") from error

    def open_for_stream(self, relative_path: str) -> BinaryIO:
        """Open a private object now, before an HTTP response is committed."""

        path = self._path_for(relative_path)
        try:
            return path.open("rb")
        except FileNotFoundError as error:
            raise StoragePathError("private storage object is unavailable") from error

    def iter_open_file(self, handle: BinaryIO, *, chunk_size: int = 64 * 1024) -> Iterator[bytes]:
        """Yield an already-validated private handle and always close it."""

        if chunk_size < 1:
            handle.close()
            raise ValueError("chunk_size must be positive")
        with handle:
            yield from iter(lambda: handle.read(chunk_size), b"")

    def iter_bytes(self, relative_path: str, *, chunk_size: int = 64 * 1024) -> Iterator[bytes]:
        """Read a private object in bounded chunks for authenticated downloads."""

        yield from self.iter_open_file(
            self.open_for_stream(relative_path),
            chunk_size=chunk_size,
        )

    def write_partition(
        self,
        participant_id: uuid.UUID,
        metric: MetricName,
        local_date: date,
        rows: Sequence[StepInterval] | Sequence[HeartRateSample],
    ) -> StoredPartition:
        """Write an immutable typed Parquet partition with zstd compression."""

        if metric not in {"steps", "heart_rate"}:
            raise ValueError("metric must be steps or heart_rate")
        if not rows:
            raise ValueError("empty partitions are not persisted")
        if any(row.local_date != local_date for row in rows):
            raise ValueError("partition rows must use the named local date")
        relative = (
            f"normalized/{participant_id}/{metric}/{local_date.isoformat()}/{uuid.uuid4()}.parquet"
        )
        return self._write_parquet(relative, metric, rows)

    def write_source_snapshot(
        self,
        participant_id: uuid.UUID,
        metric: MetricName,
        rows: Sequence[StepInterval] | Sequence[HeartRateSample],
    ) -> StoredPartition:
        """Persist one immutable typed batch of current source observations.

        Current-source identities point at a row ordinal in this file.  Fixed
        row groups let publication read only the bounded candidate groups needed
        for a replacement without scanning historic canonical partitions.
        """

        if metric not in {"steps", "heart_rate"}:
            raise ValueError("metric must be steps or heart_rate")
        if not rows:
            raise ValueError("empty source snapshots are not persisted")
        relative = f"normalized/source-snapshots/{participant_id}/{metric}/{uuid.uuid4()}.parquet"
        return self._write_parquet(
            relative,
            metric,
            rows,
            row_group_size=_SOURCE_SNAPSHOT_ROW_GROUP_SIZE,
        )

    def _write_parquet(
        self,
        relative: str,
        metric: MetricName,
        rows: Sequence[StepInterval] | Sequence[HeartRateSample],
        *,
        row_group_size: int | None = None,
    ) -> StoredPartition:
        target = self._path_for(relative)
        self._ensure_parent(target)
        temporary = target.with_name(f".{target.name}.{uuid.uuid4().hex}.tmp")
        table = self._partition_table(metric, rows)
        try:
            self._create_private_file(temporary)
            write_kwargs: dict[str, int | str] = {"compression": "zstd", "version": "2.6"}
            if row_group_size is not None:
                write_kwargs["row_group_size"] = row_group_size
            pq.write_table(table, temporary, **write_kwargs)
            os.replace(temporary, target)
        finally:
            if temporary.exists():
                temporary.unlink()
        return StoredPartition(
            relative_path=relative,
            content_digest=self._digest_path(target),
            row_count=len(rows),
        )

    def read_parquet(self, relative_path: str) -> pa.Table:
        path = self._path_for(relative_path)
        try:
            return pq.read_table(path)
        except FileNotFoundError as error:
            raise StoragePathError("private storage object is unavailable") from error

    def read_steps(self, relative_path: str) -> list[StepInterval]:
        table = self.read_parquet(relative_path).to_pylist()
        return self._steps_from_rows(table)

    @staticmethod
    def _steps_from_rows(table: Sequence[dict]) -> list[StepInterval]:
        return [
            StepInterval(
                start_time_utc=row["start_time_utc"],
                end_time_utc=row["end_time_utc"],
                start_offset_seconds=row["start_offset_seconds"],
                end_offset_seconds=row["end_offset_seconds"],
                local_date=row["local_date"],
                count=row["count"],
                source_key=row["source_key"],
                source_revision=row["source_revision"],
                source_origin=row["source_origin"],
                lineage=tuple(json.loads(row["lineage_json"])),
                input_lineage=_parse_input_lineage(row["input_lineage_json"]),
                quality_flags=row["quality_flags"],
            )
            for row in table
        ]

    def read_heart_rate(self, relative_path: str) -> list[HeartRateSample]:
        table = self.read_parquet(relative_path).to_pylist()
        return self._heart_rate_from_rows(table)

    @staticmethod
    def _heart_rate_from_rows(table: Sequence[dict]) -> list[HeartRateSample]:
        return [
            HeartRateSample(
                sample_time_utc=row["sample_time_utc"],
                offset_seconds=row["offset_seconds"],
                local_date=row["local_date"],
                beats_per_minute=row["beats_per_minute"],
                source_key=row["source_key"],
                source_revision=row["source_revision"],
                source_origin=row["source_origin"],
                lineage=tuple(json.loads(row["lineage_json"])),
                input_lineage=_parse_input_lineage(row["input_lineage_json"]),
                quality_flags=row["quality_flags"],
            )
            for row in table
        ]

    def read_source_snapshot_rows(
        self,
        metric: MetricName,
        locations: Sequence[tuple[str, int]],
    ) -> list[StepInterval] | list[HeartRateSample]:
        """Read selected source snapshot rows by ordinal and preserve request order."""

        if metric not in {"steps", "heart_rate"}:
            raise ValueError("metric must be steps or heart_rate")
        grouped: dict[str, list[int]] = {}
        for relative_path, row_index in locations:
            if type(row_index) is not int or row_index < 0:
                raise StoragePathError("source snapshot row reference is invalid")
            grouped.setdefault(relative_path, []).append(row_index)
        loaded: dict[tuple[str, int], dict] = {}
        for relative_path, indexes in grouped.items():
            path = self._path_for(relative_path)
            try:
                parquet = pq.ParquetFile(path)
            except FileNotFoundError as error:
                raise StoragePathError("private storage object is unavailable") from error
            by_group: dict[int, list[int]] = {}
            for row_index in set(indexes):
                group = row_index // _SOURCE_SNAPSHOT_ROW_GROUP_SIZE
                by_group.setdefault(group, []).append(row_index)
            if any(group >= parquet.num_row_groups for group in by_group):
                raise StoragePathError("source snapshot row reference is unavailable")
            for group, group_indexes in by_group.items():
                rows = parquet.read_row_group(group).to_pylist()
                group_start = group * _SOURCE_SNAPSHOT_ROW_GROUP_SIZE
                for row_index in group_indexes:
                    local_index = row_index - group_start
                    if local_index >= len(rows):
                        raise StoragePathError("source snapshot row reference is unavailable")
                    loaded[(relative_path, row_index)] = rows[local_index]
        raw_rows = [loaded[(relative_path, row_index)] for relative_path, row_index in locations]
        if metric == "steps":
            return self._steps_from_rows(raw_rows)
        return self._heart_rate_from_rows(raw_rows)

    @staticmethod
    def _digest_path(path: Path) -> str:
        digest = hashlib.sha256()
        with path.open("rb") as handle:
            for block in iter(lambda: handle.read(1024 * 1024), b""):
                digest.update(block)
        return digest.hexdigest()

    @staticmethod
    def _partition_table(
        metric: MetricName, rows: Sequence[StepInterval] | Sequence[HeartRateSample]
    ) -> pa.Table:
        if metric == "steps":
            step_rows = list(rows)
            if not all(isinstance(row, StepInterval) for row in step_rows):
                raise TypeError("steps partitions require StepInterval rows")
            return pa.Table.from_pylist(
                [
                    {
                        "start_time_utc": row.start_time_utc,
                        "end_time_utc": row.end_time_utc,
                        "start_offset_seconds": row.start_offset_seconds,
                        "end_offset_seconds": row.end_offset_seconds,
                        "local_date": row.local_date,
                        "count": row.count,
                        "source_key": row.source_key,
                        "source_revision": row.source_revision,
                        "source_origin": row.source_origin,
                        "lineage_json": json.dumps(row.lineage, separators=(",", ":")),
                        "input_lineage_json": _input_lineage_json(row.input_lineage),
                        "quality_flags": row.quality_flags,
                    }
                    for row in step_rows
                ],
                schema=_STEPS_SCHEMA,
            )
        heart_rate_rows = list(rows)
        if not all(isinstance(row, HeartRateSample) for row in heart_rate_rows):
            raise TypeError("heart_rate partitions require HeartRateSample rows")
        return pa.Table.from_pylist(
            [
                {
                    "sample_time_utc": row.sample_time_utc,
                    "offset_seconds": row.offset_seconds,
                    "local_date": row.local_date,
                    "beats_per_minute": row.beats_per_minute,
                    "source_key": row.source_key,
                    "source_revision": row.source_revision,
                    "source_origin": row.source_origin,
                    "lineage_json": json.dumps(row.lineage, separators=(",", ":")),
                    "input_lineage_json": _input_lineage_json(row.input_lineage),
                    "quality_flags": row.quality_flags,
                }
                for row in heart_rate_rows
            ],
            schema=_HEART_RATE_SCHEMA,
        )


def _input_lineage_json(lineage: tuple[tuple[str, str | None], ...]) -> str:
    return json.dumps(lineage, separators=(",", ":"))


def _parse_input_lineage(encoded: str) -> tuple[tuple[str, str | None], ...]:
    parsed = json.loads(encoded)
    if type(parsed) is not list:
        raise StoragePathError("stored input lineage is malformed")
    result: list[tuple[str, str | None]] = []
    for item in parsed:
        if (
            type(item) is not list
            or len(item) != 2
            or type(item[0]) is not str
            or (item[1] is not None and type(item[1]) is not str)
        ):
            raise StoragePathError("stored input lineage is malformed")
        result.append((item[0], item[1]))
    return tuple(result)
