import csv
import io
from datetime import datetime, timedelta

from fastapi import APIRouter, Depends
from fastapi.responses import StreamingResponse

from app.dependencies import get_current_user
from app.repositories import intraday_repo, sleep_repo, summary_repo

router = APIRouter(prefix="/export", tags=["export"])


@router.get("/summary/{user_id}")
async def export_summary_csv(
    user_id: str,
    start_date: str,
    end_date: str,
    user: dict = Depends(get_current_user),
) -> StreamingResponse:
    """Export daily summaries as CSV (replaces save_user_summary_csv.py)."""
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
        distances = summary.get("distances", [])
        total_dist = next(
            (d["distance"] for d in distances if d.get("activity") == "total"), 0
        )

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

    output.seek(0)
    filename = f"summary_{user_id}_{start_date}_{end_date}.csv"
    return StreamingResponse(
        iter([output.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": f"attachment; filename={filename}"},
    )


@router.get("/intraday/{collection}/{user_id}")
async def export_intraday_csv(
    collection: str,
    user_id: str,
    start_date: str,
    end_date: str,
    user: dict = Depends(get_current_user),
) -> StreamingResponse:
    """Export intraday data as CSV (replaces save_user_intraday.py)."""
    docs = await intraday_repo.find_range(collection, user_id, start_date, end_date)

    output = io.StringIO()
    writer = csv.writer(output)

    # Build minute headers (00:00 to 23:59)
    minutes = [f"{h:02d}:{m:02d}" for h in range(24) for m in range(60)]
    writer.writerow(["user_id", "date"] + minutes)

    for doc in docs:
        data = doc.get("data", {})
        # Find the intraday dataset
        dataset = {}
        for key, val in data.items():
            if isinstance(val, dict) and "dataset" in val:
                for point in val["dataset"]:
                    time_str = point.get("time", "")[:5]  # "HH:MM"
                    dataset[time_str] = point.get("value", -1)

        row = [user_id, doc["date"]]
        for minute in minutes:
            row.append(dataset.get(minute, -1))
        writer.writerow(row)

    output.seek(0)
    filename = f"{collection}_{user_id}_{start_date}_{end_date}.csv"
    return StreamingResponse(
        iter([output.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": f"attachment; filename={filename}"},
    )


@router.get("/sleep/{user_id}")
async def export_sleep_csv(
    user_id: str,
    start_date: str,
    end_date: str,
    user: dict = Depends(get_current_user),
) -> StreamingResponse:
    """Export sleep data as CSV (replaces save_user_sleep.py)."""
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

    output.seek(0)
    filename = f"sleep_{user_id}_{start_date}_{end_date}.csv"
    return StreamingResponse(
        iter([output.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": f"attachment; filename={filename}"},
    )


def _extract_hr_zones(zones: list[dict]) -> dict[str, int]:
    result: dict[str, int] = {}
    for zone in zones:
        name = zone.get("name", "")
        result[name] = zone.get("minutes", 0)
    return result
