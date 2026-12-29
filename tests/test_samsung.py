"""An invented export in the shape that Samsung Health writes."""
import csv
import io
import json
import os
import time
import zipfile

import pytest
from test_healthdash import api, fresh, user  # noqa: F401  (fixtures)

from app import clock, db, ingest, samsung, stats

STAMP = "20260401120000"


def table(name, columns, *rows, prefix="", trailing=True):
    """The CSV: a line about the table, the columns (some with the table in front), then rows ending in a comma."""
    out = io.StringIO()
    out.write(f"{name},7006003,6\n")
    write = csv.writer(out, lineterminator="\n")
    write.writerow([(prefix if not c.startswith("~") else "") + c.lstrip("~") for c in columns])
    for r in rows:
        write.writerow([*r, ""] if trailing else r)
    return f"{name}.{STAMP}.csv", "\ufeff" + out.getvalue()


def ms(text):
    return int(clock.parse(text + "+00:00").timestamp() * 1000)


def export(*extra, leave_out=()):
    hr, ex, sl = "com.samsung.health.heart_rate.", "com.samsung.health.exercise.", "com.samsung.health.sleep."
    utc2 = "UTC+0200"
    files = dict([
        table("com.samsung.shealth.step_daily_trend", ["source_type", "count", "distance", "day_time"],
              [-2, 9000, 6500.5, ms("2024-01-10T00:00:00")], [0, 7000, 5000, ms("2024-01-10T00:00:00")],
              [3, 9500, 6900, ms("2024-01-10T00:00:00")], [0, 0, 0, ms("2024-01-12T00:00:00")]),
        table("com.samsung.shealth.tracker.pedometer_day_summary", ["step_count", "distance", "day_time", "deviceuuid"],
              [4000, 3000, "2023-12-31 00:00:00.000", "a"], [4200, 3100, "2023-12-31 00:00:00.000", "b"]),
        table("com.samsung.shealth.calories_burned.details", ["day_time", "active_calorie", "rest_calorie"],
              ["2024-01-10 00:00:00.000", 420.5, 1700], prefix="com.samsung.shealth.calories_burned."),
        table("com.samsung.health.floors_climbed", ["start_time", "time_offset", "floor", "deviceuuid"],
              ["2024-01-10 08:00:00.000", utc2, 3, "a"], ["2024-01-10 09:00:00.000", utc2, 4, "a"],
              ["2024-01-10 09:00:00.000", utc2, 5, "b"]),
        table("com.samsung.shealth.tracker.heart_rate",
              ["~source", "start_time", "end_time", "time_offset", "heart_rate", "min", "max", "binning_data", "datauuid"],
              ["", "2024-01-10 08:00:00.000", "2024-01-10 08:59:00.000", utc2, 70, 60, 90, "h1.binning_data.json", "h1"],
              ["", "2024-01-10 12:00:00.000", "2024-01-10 12:00:00.000", utc2, 65, 0, 0, "", "h2"], prefix=hr),
        table("com.samsung.health.hrv", ["start_time", "time_offset", "binning_data"],
              ["2024-01-10 01:00:00.000", utc2, "v1.binning_data.json"]),
        table("com.samsung.shealth.tracker.oxygen_saturation", ["start_time", "time_offset", "spo2"],
              ["2024-01-10 02:00:00.000", utc2, 96], prefix="com.samsung.health.oxygen_saturation."),
        table("com.samsung.health.respiratory_rate", ["start_time", "time_offset", "average", "is_outlier"],
              ["2024-01-10 02:00:00.000", utc2, 14.5, 0], ["2024-01-10 03:00:00.000", utc2, 40, 1]),
        table("com.samsung.health.skin_temperature", ["start_time", "time_offset", "temperature", "baseline"],
              ["2024-01-10 02:00:00.000", utc2, 34.6, 34.2], ["2024-01-11 02:00:00.000", utc2, 34.6, ""]),
        table("com.samsung.health.weight", ["start_time", "time_offset", "weight", "body_fat", "fat_free_mass"],
              ["2024-01-10 05:30:00.000", utc2, 81.4, 19.5, 65.1], ["rubbish", utc2, 80, "", ""]),
        # From 23:30 to 07:00 in Vilnius: belongs to the 10th.
        table("com.samsung.shealth.sleep", ["~efficiency", "start_time", "end_time", "time_offset", "datauuid"],
              [90, "2024-01-09 21:30:00.000", "2024-01-10 05:00:00.000", utc2, "s1"],
              ["", "2024-01-10 21:30:00.000", "2024-01-11 05:30:00.000", utc2, "s2"], prefix=sl),
        table("com.samsung.health.sleep_stage", ["start_time", "end_time", "stage", "sleep_id", "time_offset"],
              ["2024-01-09 21:30:00.000", "2024-01-10 01:30:00.000", 40002, "s1", utc2],
              ["2024-01-10 01:30:00.000", "2024-01-10 03:00:00.000", 40003, "s1", utc2],
              ["2024-01-10 03:00:00.000", "2024-01-10 04:30:00.000", 40004, "s1", utc2],
              ["2024-01-10 04:30:00.000", "2024-01-10 05:00:00.000", 40001, "s1", utc2]),
        table("com.samsung.shealth.exercise",
              ["~title", "start_time", "end_time", "time_offset", "exercise_type", "duration", "distance", "calorie",
               "mean_heart_rate", "max_heart_rate", "count", "count_type", "vo2_max", "datauuid"],
              ["", "2024-01-10 15:00:00.000", "2024-01-10 15:31:00.000", utc2, 1002, 1800000, 5000, 380, 151, 172, 5100,
               30001, 46.5, "e1"],
              ["", "2024-01-11 15:00:00.000", "2024-01-11 16:00:00.000", utc2, 14001, 3600000, 1500, 500, "", "", 900,
               30002, "", "e2"], prefix=ex),
        table("com.samsung.health.water_intake", ["start_time", "time_offset", "amount", "datauuid"],
              ["2024-01-10 08:00:00.000", utc2, 250, "w1"], ["2024-01-10 09:00:00.000", utc2, 500, "w2"]),
        table("com.samsung.health.food_info", ["datauuid", "name", "calorie", "protein", "carbohydrate", "total_fat"],
              ["f1", "Porridge", 100, 4, 18, 2]),
        table("com.samsung.health.food_intake", ["start_time", "time_offset", "calorie", "meal_type", "food_info_id", "datauuid"],
              ["2024-01-10 06:00:00.000", utc2, 300, 100001, "f1", "i1"]),
        table("com.samsung.health.nutrition", ["start_time", "time_offset", "title", "calorie", "protein", "meal_type", "datauuid"],
              ["2024-01-10 06:00:00.000", utc2, "Breakfast", 300, 12, 100001, "n1"],
              ["2024-01-11 12:00:00.000", utc2, "Lunch", 700, 30, 100002, "n2"]),
        table("com.samsung.shealth.vitality_score", ["day_time", "total_score"], ["2024-01-10 00:00:00.000", 80]),
    ])
    files["jsons/com.samsung.shealth.tracker.heart_rate/h/h1.binning_data.json"] = json.dumps([
        {"heart_rate": 60, "heart_rate_min": 55, "heart_rate_max": 66, "start_time": ms("2024-01-10T08:01:00")},
        {"heart_rate": 80, "heart_rate_min": 75, "heart_rate_max": 99, "start_time": ms("2024-01-10T08:02:00")},
        {"heart_rate": 100, "start_time": ms("2024-01-10T08:16:00")}])
    files["jsons/com.samsung.health.hrv/v/v1.binning_data.json"] = json.dumps([{"sdnn": 50, "rmssd": 40}, {"sdnn": 52, "rmssd": 44}])
    files.update(extra)
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for name, text in files.items():
            if not any(part in name for part in leave_out):
                z.writestr(f"samsunghealth_someone_{STAMP}/{name}", text)
    return out.getvalue()


@pytest.fixture
def uid(user):  # noqa: F811
    return user["id"]


@pytest.fixture
def load(uid, tmp_path):
    def run(data):
        file = tmp_path / "x.zip"
        file.write_bytes(data)
        return samsung.load(uid, file)
    return run


def days(uid, d0="2023-12-31", d1="2024-01-12"):
    with db.ro() as con:
        return stats.daily(con, uid, d0, d1)


def test_import(uid, load):
    for _ in range(2):  # a second time changes nothing
        out = load(export())
        assert (out["first"], out["last"], out["skipped"], out["useless"]) == ("2023-12-31", "2024-01-11", 1, [])
        assert out["counts"] == {"days of steps": 2, "nights": 2, "workouts": 2, "days with heart rate": 1, "weigh-ins": 1,
                                 "drinks": 2, "foods": 2}
        got = days(uid)
        d = got["2024-01-10"]
        assert got["2023-12-31"]["steps"] == 4200 and got["2024-01-12"].get("steps") is None
        assert (d["steps"], d["distance"], d["floors"]) == (9000, 6500.5, 7)  # Samsung's own sum, not the busiest device
        assert (d["active_kcal"], d["total_kcal"]) == (420.5, 2120.5)
        assert (d["hr_min"], d["hr_max"], round(d["heart_rate"], 1)) == (55, 100, round((70 + 100 + 65) / 3, 1))
        assert (d["hrv"], d["spo2"], d["respiratory_rate"], round(d["skin_temp_delta"], 2)) == (42, 96, 14.5, .4)
        assert (d["weight"], d["body_fat"], d["lean_mass"], d["vo2_max"]) == (81.4, 19.5, 65.1, 46.5)
        assert (d["sleep_h"], d["light_h"], d["deep_h"], d["rem_h"], d["awake_h"]) == (7, 4, 1.5, 1.5, .5)
        assert got["2024-01-11"]["sleep_h"] == 8 and got["2024-01-11"].get("deep_h") is None
        assert (d["workouts"], d["run_km"], d["active_min"], got["2024-01-11"]["swim_m"]) == (1, 5, 30, 1500)
        assert (d["water_ml"], d["kcal"], d["protein"], d["carbs"], d["fat"]) == (750, 300, 12, 54, 6)
        assert (got["2024-01-11"]["kcal"], got["2024-01-11"]["protein"]) == (700, 30)
    with db.ro() as con:
        run = con.execute("SELECT * FROM activities WHERE type='run'").fetchone()
        assert (run["steps"], run["avg_hr"], run["calories"], run["title"]) == (5100, 151, 380, "Run")
        assert con.execute("SELECT steps FROM activities WHERE type='swim'").fetchone()[0] is None  # those were strokes


def phone_sent():
    meta = lambda i: {"metadata": {"id": i, "data_origin": "com.sec.android.app.shealth"}}
    at = lambda t: f"2024-01-{t}:00+02:00"
    return {
        "timezone": "Europe/Vilnius",
        "steps": [{"count": 9000, "start_time": at("10T00:00"), "end_time": at("11T00:00")}],
        "sleep": [{"session_end_time": at("10T07:00"), "duration_seconds": 27000, "stages": [], **meta("p1")}],
        "exercise": [{"start_time": at("10T17:00"), "end_time": at("10T17:30"), "duration_seconds": 1800, "type": 57, **meta("p2")},
                     {"start_time": at("11T17:00"), "end_time": at("11T18:00"), "duration_seconds": 3600, "type": 0, **meta("p3")}],
        "hydration": [{"start_time": at("10T10:00"), "liters": .75, **meta("p4")}],
        "nutrition": [{"start_time": at("10T08:00"), "calories": 300, "meal_type": "breakfast", **meta("p5")}]}


@pytest.mark.parametrize("phone_first", [True, False])
def test_nothing_counts_twice(uid, load, phone_first):
    steps = [lambda: ingest.ingest(uid, phone_sent()), lambda: load(export())]
    for step in steps if phone_first else steps[::-1]:
        step()
    got = days(uid)
    d = got["2024-01-10"]
    assert (d["steps"], d["sleep_h"], d["water_ml"], d["kcal"], d["workouts"], d["active_min"]) == (9000, 7.5, 750, 300, 1, 30)
    assert (got["2024-01-11"]["workouts"], got["2024-01-11"]["kcal"], got["2024-01-11"]["sleep_h"]) == (1, 700, 8)
    with db.ro() as con:
        assert con.execute("SELECT COUNT(*) FROM sleep").fetchone()[0] == 2
    samsung.remove(uid)
    d = days(uid)["2024-01-10"]
    assert (d["steps"], d["sleep_h"], d["water_ml"], d["workouts"], d.get("weight")) == (9000, 7.5, 750, 1, None)
    assert days(uid)["2023-12-31"].get("steps") is None


def night(uid, day, bpm, hours=8):
    """Asleep from midnight, with one heart rate per quarter of an hour."""
    start = clock.parse(day + "T00:00:00").timestamp()
    with db.tx() as con:
        con.execute("INSERT INTO sleep (user_id,ext_id,source,day,start_ts,end_ts) VALUES (?,?,'hc',?,?,?)",
                    (uid, day, day, start, start + hours * 3600))
        for i, v in enumerate(bpm):
            ingest.put_sample(con, uid, "heart_rate", f"at:{start + i * 900}", "x", start + i * 900, day, v)


def test_resting_heart_rate_is_estimated(uid, api):  # noqa: F811
    calm = [60] * 10 + [44, 58] + [50, 52] + [60] * 18  # a dip to 44 is not a steady half hour
    night(uid, "2026-03-18", calm + [40, 40])  # after waking up at 8: does not count
    night(uid, "2026-03-19", [55] * 11)  # too little was measured
    get = lambda day: api.get(f"/api/day?date={day}").get_json()["summary"]
    d = get("2026-03-18")
    assert (d["resting_hr"], d["resting_hr_estimated"], d["hr_min"]) == (51, True, 40)
    assert get("2026-03-19").get("resting_hr") is None
    trend = api.get("/api/trends/resting_hr?days=30").get_json()
    assert (trend["summary"]["average"], trend["estimated"]) == (51, 1)
    with db.tx() as con:  # measured by another app, or entered
        ingest.put_sample(con, uid, "resting_hr", "own", "x", clock.parse("2026-03-18T09:00:00").timestamp(), "2026-03-18", 48)
    d = get("2026-03-18")
    assert d["resting_hr"] == 48 and "resting_hr_estimated" not in d


def test_water_that_comes_back_from_samsung_counts_once(uid, api, load):  # noqa: F811
    api.post("/api/water", json={"ml": 250, "at": "2024-01-10T08:00:20Z"})
    ingest.ingest(uid, {"timezone": "Europe/Vilnius", "hydration": [
        {"start_time": "2024-01-10T10:00:19+02:00", "liters": .25, "metadata": {"id": "echo", "data_origin": "s"}},
        {"start_time": "2024-01-10T11:00:00+02:00", "liters": .25, "metadata": {"id": "other", "data_origin": "s"}}]})
    assert days(uid)["2024-01-10"]["water_ml"] == 500
    samsung.remove(uid)
    with db.tx() as con:
        con.execute("DELETE FROM water WHERE source='hc'")
    load(export())  # has 250 at the same minute, and 500 an hour later
    assert days(uid)["2024-01-10"]["water_ml"] == 750


def test_unknown_columns_are_reported(uid, load, caplog):
    out = load(export(table("com.samsung.health.weight", ["when", "kilos"], ["2024-01-10", 80])))
    assert out["useless"] == ["weight"] and "when, kilos" in caplog.text
    assert out["counts"]["nights"] == 2  # the rest still arrives


def test_times():
    assert samsung.instant("2024-01-10 08:00:00.000") == samsung.instant(str(ms("2024-01-10T08:00:00")))
    assert samsung.instant("2024-01-10T10:00:00+02:00") == samsung.instant("2024-01-10 08:00:00.000")
    late = samsung.instant("2024-01-10 23:30:00.000")
    assert [samsung.local_day(late, o) for o in ("UTC+0200", "UTC-0500", "7200000", "UTC+0000")] == [
        "2024-01-11", "2024-01-10", "2024-01-11", "2024-01-10"]


HEAD = {"X-Requested-With": "HealthDash", "Content-Type": "application/octet-stream"}


def upload(api, data, size=1000):  # noqa: F811
    for at in range(0, len(data), size):
        assert api.post(f"/api/samsung/piece?at={at}", data=data[at:at + size], headers=HEAD).status_code == 200
    assert api.post("/api/samsung", headers=HEAD).status_code == 200
    for _ in range(100):
        status = api.get("/api/samsung").get_json()["status"]
        if status["state"] != "running":
            return status
        time.sleep(.05)


def test_upload(api, uid):  # noqa: F811
    status = upload(api, export())
    assert status["state"] == "done" and status["counts"]["nights"] == 2
    assert api.get("/api/me").get_json()["samsung"]["counts"] == status["counts"]
    assert api.get("/api/day?date=2024-01-10").get_json()["summary"]["steps"] == 9000
    assert api.delete("/api/samsung", headers=HEAD).status_code == 200
    assert api.get("/api/me").get_json()["samsung"] is None
    assert "complete ZIP" in upload(api, export()[:3000])["error"]
    assert "no Samsung Health data" in upload(api, export(leave_out=["com.samsung"]))["error"]
    assert not os.path.exists(samsung.path(uid))
    assert api.post("/api/samsung", headers=HEAD).status_code == 400  # nothing uploaded
    api.post("/api/samsung/piece?at=0", data=b"abc", headers=HEAD)
    assert api.post("/api/samsung/piece?at=9", data=b"abc", headers=HEAD).status_code == 400
    samsung.clean_up()
    assert not os.path.exists(samsung.path(uid))
