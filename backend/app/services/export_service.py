"""CSV export service (replaces save_user_intraday.py, save_user_summary_csv.py, save_user_sleep.py)."""

import csv
import io
from typing import TextIO

from app.repositories import intraday_repo, sleep_repo, summary_repo


async def export_summary_csv(user_id: str, start_date: str, end_date: str) -> str:
    """Generate daily summary CSV content."""
    docs = await summary_repo.find_range(user_id, start_date, end_date)
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow([
        "user_id", "date", "steps", "distance_total", "caloriesOut", "caloriesBMR",
        "activityCalories", "sedentaryMinutes", "lightlyActiveMinutes",
        "fairlyActiveMinutes", "veryActiveMinutes", "restingHeartRate",
        "HRzone_OutOfRange_minutes", "HRzone_FatBurn_minutes",
        "HRzone_Cardio_minutes", "HRzone_Peak_minutes",
    ])

    for doc in docs:
        summary = doc.get("data", {}).get("summary", {})
        hr_zones = _extract_hr_zones(summary.get("heartRateZones", []))
        total_dist = _get_total_distance(summary.get("distances", []))

        writer.writerow([
            user_id, doc["date"],
            summary.get("steps", 0), total_dist,
            summary.get("caloriesOut", 0), summary.get("caloriesBMR", 0),
            summary.get("activityCalories", 0), summary.get("sedentaryMinutes", 0),
            summary.get("lightlyActiveMinutes", 0), summary.get("fairlyActiveMinutes", 0),
            summary.get("veryActiveMinutes", 0), summary.get("restingHeartRate", ""),
            hr_zones.get("Out of Range", 0), hr_zones.get("Fat Burn", 0),
            hr_zones.get("Cardio", 0), hr_zones.get("Peak", 0),
        ])

    return output.getvalue()


async def export_intraday_csv(
    collection: str, user_id: str, start_date: str, end_date: str
) -> str:
    """Generate intraday CSV content with minute-by-minute data."""
    docs = await intraday_repo.find_range(collection, user_id, start_date, end_date)
    output = io.StringIO()
    writer = csv.writer(output)

    minutes = [f"{h:02d}:{m:02d}" for h in range(24) for m in range(60)]
    writer.writerow(["user_id", "date"] + minutes)

    for doc in docs:
        data = doc.get("data", {})
        dataset: dict[str, int] = {}
        for val in data.values():
            if isinstance(val, dict) and "dataset" in val:
                for point in val["dataset"]:
                    time_str = point.get("time", "")[:5]
                    dataset[time_str] = point.get("value", -1)

        row = [user_id, doc["date"]] + [dataset.get(m, -1) for m in minutes]
        writer.writerow(row)

    return output.getvalue()


async def export_sleep_csv(user_id: str, start_date: str, end_date: str) -> str:
    """Generate sleep CSV content."""
    docs = await sleep_repo.find_range(user_id, start_date, end_date)
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow([
        "user_id", "date", "main_efficiency", "main_timeInBed",
        "main_minutesAsleep", "main_minutesAwake",
        "main_startTime", "main_endTime", "main_type",
    ])

    for doc in docs:
        sleep_records = doc.get("data", {}).get("sleep", [])
        main = next((s for s in sleep_records if s.get("isMainSleep")), None)
        if main:
            writer.writerow([
                user_id, doc["date"],
                main.get("efficiency", ""),
                main.get("timeInBed", ""),
                main.get("minutesAsleep", ""),
                main.get("minutesAwake", ""),
                main.get("startTime", ""),
                main.get("endTime", ""),
                main.get("type", ""),
            ])

    return output.getvalue()


def _extract_hr_zones(zones: list[dict]) -> dict[str, int]:
    return {zone.get("name", ""): zone.get("minutes", 0) for zone in zones}


def _get_total_distance(distances: list[dict]) -> float:
    return next(
        (d["distance"] for d in distances if d.get("activity") == "total"), 0.0
    )
