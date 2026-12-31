import io
import json
import os
import random
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
from zoneinfo import ZoneInfo

import pytest

os.environ["HEALTHDASH_DEV"] = "1"
sys.path.insert(0, str(Path(__file__).parents[1] / "healthdash"))
from app import accounts, clock, db, hass, hevy, ingest, nutrition, stats, trends, web  # noqa: E402


@pytest.fixture(autouse=True)
def fresh(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "t.db"))
    monkeypatch.setattr(clock, "TZ", ZoneInfo("Europe/Vilnius"))
    monkeypatch.setattr(clock, "today", lambda: "2026-03-20")  # a Friday
    db.migrate()


@pytest.fixture
def user():
    return db.ensure_user("dev", "Dev")


@pytest.fixture
def api():
    return browser()


def browser(**environ):
    """A client that sends what the page sends."""
    client = web.ui_app().test_client()
    client.environ_base.update(HTTP_X_REQUESTED_WITH="HealthDash", **environ)
    return client


def day(uid, d):
    with db.ro() as con:
        return stats.daily(con, uid, d, d)[d]


def send(uid, **payload):
    return ingest.ingest(uid, {"timezone": "Europe/Vilnius", "app_version": "1", **payload})


def steps(count, start, end, **meta):
    return {"count": count, "start_time": start, "end_time": end, **({"metadata": meta} if meta else {})}


# ---- totals ----

def test_daily_total_grows_and_is_not_added_up(user):
    send(user["id"], steps=[steps(1000, "2026-03-20T00:00:00+02:00", "2026-03-20T09:12:33.5+02:00")])
    send(user["id"], steps=[steps(4000, "2026-03-20T00:00:00+02:00", "2026-03-20T15:12:33.5+02:00")])
    assert day(user["id"], "2026-03-20")["steps"] == 4000


def test_clipped_oldest_day_does_not_replace_the_full_day(user):
    send(user["id"], steps=[steps(9000, "2026-03-18T00:00:00+02:00", "2026-03-19T00:00:00+02:00")])
    for start in ("09:12:33.5", "21:40:01.2"):
        send(user["id"], steps=[steps(500, f"2026-03-18T{start}+02:00", "2026-03-19T00:00:00+02:00")])
    assert day(user["id"], "2026-03-18")["steps"] == 9000


def test_buckets_add_up_and_resend_is_harmless(user):
    b = [steps(100, "2026-03-20T08:00:00+02:00", "2026-03-20T08:15:00+02:00"),
         steps(200, "2026-03-20T08:15:00+02:00", "2026-03-20T08:30:00+02:00")]
    send(user["id"], steps=b)
    send(user["id"], steps=b)
    assert day(user["id"], "2026-03-20")["steps"] == 300


def test_two_apps_counting_the_same_steps_count_once_and_deletion_works(user):
    send(user["id"], steps=[
        steps(3000, "2026-03-20T08:00:00+02:00", "2026-03-20T09:00:00+02:00", id="a", data_origin="samsung"),
        steps(1000, "2026-03-20T10:00:00+02:00", "2026-03-20T11:00:00+02:00", id="b", data_origin="samsung"),
        steps(3500, "2026-03-20T08:00:00+02:00", "2026-03-20T11:00:00+02:00", id="c", data_origin="google")])
    assert day(user["id"], "2026-03-20")["steps"] == 4000
    send(user["id"], deleted=[{"type": "steps", "id": "a"}])
    assert day(user["id"], "2026-03-20")["steps"] == 3500


def test_utc_payload_lands_on_the_local_day(user):
    ingest.ingest(user["id"], {"timezone": "UTC", "weight": [{"kilograms": 80, "time": "2026-03-19T22:30:00Z"}]})
    assert day(user["id"], "2026-03-20")["weight"] == 80


def test_bad_record_is_skipped_not_fatal(user):
    out = send(user["id"], weight=[{"time": "nonsense", "kilograms": 1}, {"time": "2026-03-20T08:00:00+02:00", "kilograms": 81}],
               steps=["junk"])
    assert out["skipped"] == 2 and out["stored"] == {"weight": 1}


def test_heart_rate_samples_share_a_record_id(user):
    hr = [{"bpm": b, "time": f"2026-03-20T08:0{i}:00+02:00", "metadata": {"id": "x"}} for i, b in enumerate((60, 80, 100))]
    send(user["id"], heart_rate=hr)
    d = day(user["id"], "2026-03-20")
    assert (d["heart_rate"], d["hr_min"], d["hr_max"]) == (80, 60, 100)


def test_sleep_stages_awake_and_overlap(user):
    def st(k, a, b, sec):
        return {"stage": k, "start_time": a, "end_time": b, "duration_seconds": sec}
    t = "2026-03-20T07:00:00+02:00"
    night = {"session_end_time": t, "duration_seconds": 8 * 3600, "metadata": {"id": "n1"},
             "stages": [st("5", t, t, 3600), st("6", t, t, 7200), st("4", t, t, 14400), st("1", t, t, 3600)]}
    copy = {"session_end_time": "2026-03-20T07:05:00+02:00", "duration_seconds": 8 * 3600, "metadata": {"id": "n2"}}
    send(user["id"], sleep=[night, copy])
    d = day(user["id"], "2026-03-20")
    assert d["sleep_h"] == 7 and (d["deep_h"], d["rem_h"], d["light_h"]) == (1, 2, 4)


# ---- workouts ----

class FakeHevy(BaseHTTPRequestHandler):
    events, seen = [], []

    def do_GET(self):
        url = urlsplit(self.path)
        q = {k: v[0] for k, v in parse_qs(url.query).items()}
        FakeHevy.seen.append((url.path, q))
        if self.headers["api-key"] != "good":
            return self.reply(401, {})
        page, size = int(q.get("page", 1)), int(q.get("pageSize", 10))
        cut = FakeHevy.events[(page - 1) * size:page * size]
        self.reply(200, {
            "/v1/workouts/count": {"workout_count": 1},
            "/v1/workouts/events": {"page": page, "page_count": -(-len(FakeHevy.events) // size), "events": cut},
            "/v1/body_measurements": {"page": 1, "page_count": 1, "body_measurements": [{"date": "2026-03-19", "weight_kg": 82.5}]},
            "/v1/exercise_templates": {"page": 1, "page_count": 1, "exercise_templates": [
                {"id": "BP", "title": "Bench Press", "primary_muscle_group": "chest"}]},
        }[url.path])

    def reply(self, code, data):
        self.send_response(code)
        self.end_headers()
        self.wfile.write(json.dumps(data).encode())

    def log_message(self, *a):
        pass


@pytest.fixture
def hevy_server(monkeypatch):
    FakeHevy.events, FakeHevy.seen = [], []
    srv = HTTPServer(("127.0.0.1", 0), FakeHevy)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    monkeypatch.setattr(hevy, "BASE", f"http://127.0.0.1:{srv.server_port}")
    yield
    srv.shutdown()


def workout(wid, d="2026-03-20", weight=100):
    return {"type": "updated", "workout": {
        "id": wid, "title": "Push", "description": None, "start_time": f"{d}T16:00:00+00:00", "end_time": f"{d}T17:00:00+00:00",
        "exercises": [{"title": "Bench Press", "exercise_template_id": "BP", "sets": [
            {"type": "warmup", "weight_kg": 200, "reps": 5}, {"type": "normal", "weight_kg": weight, "reps": 6, "rpe": 8.5}]}]}}


def set_key(uid, key="good"):
    with db.tx() as con:
        db.set_setting(con, uid, "hevy_key", key)


def test_hevy_import_paging_update_delete(user, api, hevy_server):
    FakeHevy.events = [workout(f"w{i}", f"2026-03-{i + 1:02d}") for i in range(12)]
    set_key(user["id"])
    assert hevy.sync(user["id"])["updated"] == 12
    t = api.get("/api/training?days=30").get_json()
    assert len(t["activities"]) == 12
    assert t["muscles"] == [{"muscle": "chest", "sets": 12}]
    assert t["lifts"][0]["best_weight"] == 100 and t["lifts"][0]["e1rm"] == pytest.approx(120)  # the warm-up is ignored
    FakeHevy.events = [workout("w0", "2026-03-01", 110), {"type": "deleted", "id": "w1"}]
    hevy.sync(user["id"])
    since = [q["since"] for p, q in FakeHevy.seen if p.endswith("events")][-1]
    assert since > "2026"
    t = api.get("/api/training?days=30").get_json()
    assert len(t["activities"]) == 11 and t["lifts"][0]["best_weight"] == 110
    assert day(user["id"], "2026-03-19")["weight"] == 82.5


def test_hevy_bad_key_is_reported_and_cursor_kept(user, api, hevy_server):
    res = api.put("/api/hevy", json={"key": "bad"})
    assert res.status_code == 400 and "rejected" in res.get_json()["error"]
    set_key(user["id"], "bad")
    assert hevy.sync(user["id"])["ok"] is False
    with db.ro() as con:
        assert db.get_setting(con, user["id"], "hevy_cursor") is None
    assert "bad" not in json.dumps(api.get("/api/me").get_json()["hevy"]["connected"])


def watch(kind=70, start="2026-03-20T17:55:00+02:00", end="2026-03-20T19:05:00+02:00", wid="hc1", **extra):
    return {"type": str(kind), "start_time": start, "end_time": end, "duration_seconds": 4200,
            "avg_heart_rate_bpm": 121, "metadata": {"id": wid}, **extra}


@pytest.mark.parametrize("watch_first", [True, False])
def test_gym_session_on_watch_and_in_hevy_counts_once(user, api, hevy_server, watch_first):
    FakeHevy.events = [workout("w1")]
    set_key(user["id"])
    jobs = [lambda: send(user["id"], exercise=[watch()]), lambda: hevy.sync(user["id"])]
    for job in jobs if watch_first else reversed(jobs):
        job()
    acts = api.get("/api/day?date=2026-03-20").get_json()["activities"]
    assert len(acts) == 1
    assert acts[0]["source"] == "hevy" and acts[0]["avg_hr"] == 121 and acts[0]["also"] == "hc"
    assert day(user["id"], "2026-03-20")["active_min"] == 60


def test_run_and_swim_next_to_gym_stay_separate(user, api):
    send(user["id"], exercise=[
        watch(56, "2026-03-20T07:00:00+02:00", "2026-03-20T08:10:00+02:00", "r", distance_meters=10000),
        watch(74, "2026-03-20T12:00:00+02:00", "2026-03-20T13:10:00+02:00", "s", distance_meters=1500), watch()])
    d = day(user["id"], "2026-03-20")
    assert (d["workouts"], d["run_km"], d["swim_m"], d["strength"]) == (3, 10, 1500, 1)


def test_hidden_import_stays_hidden_after_resync(user, api):
    send(user["id"], exercise=[watch()])
    aid = api.get("/api/day?date=2026-03-20").get_json()["activities"][0]["id"]
    api.delete(f"/api/activities/{aid}")
    send(user["id"], exercise=[watch()])
    assert api.get("/api/day?date=2026-03-20").get_json()["activities"] == []


# ---- habits ----

def habit(api, **over):
    data = {"name": "Read", "kind": "check", "weekdays": 127, **over}
    res = api.post("/api/habits", json=data)
    assert res.status_code == 200, res.get_json()
    return res.get_json()["id"]


def log(api, hid, *days, value=1):
    for d in days:
        assert api.post(f"/api/habits/{hid}/log", json={"date": d, "value": value}).status_code == 200


def only(api):
    return api.get("/api/habits").get_json()["habits"][0]


def test_streak_today_is_pending_not_broken(api):
    hid = habit(api)
    log(api, hid, "2026-03-16", "2026-03-18", "2026-03-19")
    h = only(api)
    assert (h["streak"], h["best"], h["done"]) == (2, 2, False)
    log(api, hid, "2026-03-20")
    assert only(api)["streak"] == 3
    log(api, hid, "2026-03-20", value=0)
    assert only(api)["streak"] == 2


def test_weekend_off_does_not_break_a_weekday_habit(api):
    hid = habit(api, weekdays=31)
    log(api, hid, "2026-03-12", "2026-03-13", "2026-03-16", "2026-03-17", "2026-03-18", "2026-03-19")
    assert only(api)["streak"] == 6


def test_times_per_week_counts_weeks(api):
    hid = habit(api, per_week=2)
    log(api, hid, "2026-03-03", "2026-03-05", "2026-03-10", "2026-03-15", "2026-03-17")
    h = only(api)
    assert (h["streak"], h["unit_streak"], h["week_done"]) == (2, "week", 1)


def test_streak_on_a_day_off(api, monkeypatch):
    hid = habit(api, weekdays=31)
    log(api, hid, "2026-03-19", "2026-03-20")
    monkeypatch.setattr(clock, "today", lambda: "2026-03-21")
    h = only(api)
    assert h["streak"] == 2 and h["due"] is False


def test_habit_reminders(user, api):
    hid = habit(api, remind={"times": ["18:00", "08:30", "08:30"]})
    assert only(api)["remind"] == {"times": ["08:30", "18:00"]}
    base = {"name": "Read", "kind": "check", "weekdays": 127}
    assert api.put(f"/api/habits/{hid}", json=base).status_code == 200  # an older phone app knows no reminders
    assert only(api)["remind"] == {"times": ["08:30", "18:00"]}
    every = {"every": 120, "from": "09:00", "to": "21:00"}
    api.put(f"/api/habits/{hid}", json={**base, "remind": every})
    assert only(api)["remind"] == every
    for bad in ({"times": []}, {"times": ["25:00"]}, {"times": "08:00"}, {"times": [""]}, [1], {**every, "to": "09:00"},
                {**every, "every": 1}, {"every": 60}):
        assert api.put(f"/api/habits/{hid}", json={**base, "remind": bad}).status_code == 400, bad
    api.put(f"/api/habits/{hid}", json={**base, "remind": None})
    assert only(api)["remind"] is None


def test_automatic_habits_follow_data(user, api):
    habit(api, name="Steps", kind="auto", metric="steps", target=8000)
    send(user["id"], steps=[steps(9000, "2026-03-20T00:00:00+02:00", "2026-03-20T20:00:01.5+02:00")])
    h = only(api)
    assert h["done"] and h["value"] == 9000 and not h["marked"]


def test_automatic_habit_can_be_marked_by_hand(user, api):
    send(user["id"], exercise=[watch(71, "2026-03-19T07:00:00+02:00", "2026-03-19T07:15:00+02:00", "a", duration_seconds=900)])
    hid = habit(api, name="Stretch", kind="auto", metric="min:stretching", target=10)
    log(api, hid, "2026-03-20")
    h = only(api)
    assert (h["done"], h["marked"], h["value"], h["streak"], h["history"]["2026-03-20"]) == (True, True, 0, 2, [0, True])
    d = api.get("/api/day?date=2026-03-20").get_json()
    assert d["strip"][-1]["done"] == 1 and d["summary"]["active_min"] == 0  # a mark is not a workout
    log(api, hid, "2026-03-20", value=0)
    assert only(api)["done"] is False
    # Marked, and then the watch turns out to have it after all.
    log(api, hid, "2026-03-20")
    send(user["id"], exercise=[watch(71, "2026-03-20T07:00:00+02:00", "2026-03-20T07:15:00+02:00", "b", duration_seconds=900)])
    h = only(api)
    assert h["done"] and not h["marked"] and h["value"] == 15


def protect(api, hid, day, on=True):
    return api.post(f"/api/habits/{hid}/protect", json={"date": day, "on": on}).status_code


def test_streak_can_be_protected_twice_a_month(api):
    hid = habit(api)
    look = lambda d="2026-03-20": api.get(f"/api/day?date={d}").get_json()["habits"][0]
    assert not look()["can_protect"]  # no streak yet
    log(api, hid, "2026-03-14", "2026-03-15", "2026-03-17", "2026-03-19")
    assert only(api)["streak"] == 1 and look()["can_protect"]
    assert look("2026-03-16")["can_protect"] and not look("2026-03-15")["can_protect"]
    assert protect(api, hid, "2026-03-16") == 200
    h = only(api)
    assert (h["streak"], h["best"], h["passes"], h["passes_left"]) == (1, 3, ["2026-03-16"], 1)
    assert protect(api, hid, "2026-03-18") == 200
    assert only(api)["streak"] == 4 and only(api)["rate"] == 1  # the protected days count neither way
    assert protect(api, hid, "2026-03-20") == 400 and protect(api, hid, "2026-03-21") == 400
    d = api.get("/api/day?date=2026-03-18").get_json()
    assert d["habits"][0]["protected"] and {q["day"]: (q["done"], q["due"]) for q in d["strip"]}["2026-03-18"] == (0, 0)
    log(api, hid, "2026-03-18")  # done after all: the pass is free again
    assert only(api)["passes_left"] == 1 and protect(api, hid, "2026-03-20") == 200
    assert only(api)["streak"] == 5
    log(api, hid, "2026-03-18", value=0)  # three on paper, two count: the earliest
    assert only(api)["passes"] == ["2026-03-16", "2026-03-18"]
    assert protect(api, hid, "2026-03-16", on=False) == 200
    assert only(api)["passes"] == ["2026-03-18", "2026-03-20"] and only(api)["streak"] == 2


def test_long_streak_is_the_same_on_today(api):
    hid = habit(api)
    log(api, hid, *clock.days("2025-12-01", "2026-03-20"))
    assert api.get("/api/day").get_json()["habits"][0]["streak"] == only(api)["streak"] == 110


def test_protecting_two_missed_days_in_a_row(api):
    hid = habit(api)
    log(api, hid, "2026-03-16", "2026-03-17")
    can = lambda: [api.get(f"/api/day?date=2026-03-{d}").get_json()["habits"][0]["can_protect"] for d in (18, 19, 20)]
    assert can() == [True, False, False] and only(api)["streak"] == 0
    protect(api, hid, "2026-03-18")
    assert can() == [False, True, False]
    protect(api, hid, "2026-03-19")
    assert only(api)["streak"] == 2 and can() == [False, False, False]


def test_protecting_a_weekly_habit(api):
    hid = habit(api, per_week=2)
    log(api, hid, "2026-03-03", "2026-03-04", "2026-03-10")  # one short in the second week
    assert only(api)["streak"] == 0
    assert protect(api, hid, "2026-03-14") == 200
    assert only(api)["streak"] == 1 and api.get("/api/day").get_json()["habits"][0]["can_protect"]


def test_marks_survive_changing_how_a_habit_is_tracked(user, api):
    send(user["id"], exercise=[watch(71, "2026-03-10T07:00:00+02:00", "2026-03-10T07:15:00+02:00", "a", duration_seconds=900)])
    base = {"name": "Stretch", "weekdays": 127}
    hid = habit(api, **base)
    log(api, hid, "2026-03-19", "2026-03-20")
    auto = {**base, "kind": "auto", "metric": "did:stretching", "target": 1}
    assert api.put(f"/api/habits/{hid}", json=auto).status_code == 200
    assert only(api)["streak"] == 2 and only(api)["marked"]
    log(api, hid, "2026-03-18")
    api.put(f"/api/habits/{hid}", json={**base, "kind": "check"})
    assert only(api)["streak"] == 3 and only(api)["value"] == 1
    api.put(f"/api/habits/{hid}", json={**auto, "at_most": True})
    assert api.post(f"/api/habits/{hid}/log", json={"value": 1}).status_code == 400


def test_habit_follows_one_kind_of_workout(user, api):
    data = dict(name="Stretch", kind="auto", metric="did:stretching", target=1, weekdays=127)
    assert api.post("/api/habits", json=data).status_code == 400  # never done, so not offered
    stretch = lambda d, wid, minutes=15: watch(71, f"{d}T07:00:00+02:00", f"{d}T07:{minutes}:00+02:00", wid,
                                                 duration_seconds=minutes * 60)
    send(user["id"], exercise=[stretch("2026-03-19", "a"), stretch("2026-03-20", "b"), watch()])
    options = api.get("/api/me").get_json()["auto"]
    assert options["did:stretching"] == ["Stretching", "sessions"] and options["min:stretching"][1] == "min"
    habit(api, **data)
    habit(api, **{**data, "name": "Long stretch", "metric": "min:stretching", "target": 20})
    times, minutes = api.get("/api/habits").get_json()["habits"]
    assert times["done"] and times["value"] == 1 and times["streak"] == 2 and times["unit"] == "sessions"
    assert not minutes["done"] and minutes["value"] == 15 and minutes["history"]["2026-03-19"] == [15, False]
    # The same session logged by hand, under another name and by more than half at the same time, still counts once.
    api.post("/api/activities", json={"type": "yoga", "title": "Morning", "minutes": 15, "at": "2026-03-20T07:01:00+02:00"})
    acts = api.get("/api/day?date=2026-03-20").get_json()["activities"]
    assert sorted(a["title"] for a in acts) == ["Morning", "Strength training"]
    assert [h["value"] for h in api.get("/api/habits").get_json()["habits"]] == [1, 15]


def test_followed_workout_stays_on_offer(user, api):
    at = "2026-03-20T07:00:00+02:00"
    aid = api.post("/api/activities", json={"type": "yoga", "title": " Deep  Stretch ", "minutes": 10, "at": at}).get_json()["id"]
    habit(api, kind="auto", metric="did:deep stretch", target=1)
    assert only(api)["done"]
    api.delete(f"/api/activities/{aid}")
    assert not only(api)["done"]
    assert "did:deep stretch" in api.get("/api/me").get_json()["auto"]


def test_at_most_needs_something_logged(api):
    habit(api, name="Eat less", kind="auto", metric="kcal", target=2000, at_most=True)
    assert only(api)["done"] is False
    at = "2026-03-20T12:00:00+02:00"
    api.post("/api/food", json={"name": "Lunch", "meal": "lunch", "kcal": 1500, "at": at})
    assert only(api)["done"] is True
    api.post("/api/food", json={"name": "Cake", "meal": "snack", "kcal": 900, "at": at})
    assert only(api)["done"] is False


# ---- logging by hand ----

def test_food_from_macros_and_recent(api):
    api.post("/api/food", json={"name": "Eggs", "meal": "breakfast", "protein": 10, "carbs": 1, "fat": 10})
    f = api.get("/api/food/recent").get_json()["foods"][0]
    assert (f["name"], f["kcal"]) == ("Eggs", 134)


def test_water_edit(user, api):
    at = "2026-03-20T08:00:00Z"
    rid = api.post("/api/water", json={"ml": 500, "at": at}).get_json()["id"]
    assert api.put(f"/api/water/{rid}", json={"ml": 200, "at": "2026-03-19T08:00:00Z"}).status_code == 200
    assert day(user["id"], "2026-03-19")["water_ml"] == 200 and "water_ml" not in day(user["id"], "2026-03-20")
    assert api.put(f"/api/water/{rid}", json={"ml": 0, "at": at}).status_code == 400
    assert api.put(f"/api/water/{rid}", json={"ml": 5}, headers={"X-Remote-User-Id": "b"}).status_code == 404
    send(user["id"], hydration=[{"liters": 1, "start_time": at, "end_time": at}])
    imported = api.get("/api/day?date=2026-03-20").get_json()["water"][0]["id"]
    assert "Samsung Health" in api.put(f"/api/water/{imported}", json={"ml": 5}).get_json()["error"]


def test_manual_workout_edit_and_delete(api):
    w = {"type": "run", "minutes": 50, "distance_km": 10, "at": "2026-03-20T05:00:00Z"}
    aid = api.post("/api/activities", json=w).get_json()["id"]
    assert api.put(f"/api/activities/{aid}", json={**w, "distance_km": 11}).status_code == 200
    assert api.get(f"/api/activities/{aid}").get_json()["distance_m"] == 11000
    api.delete(f"/api/activities/{aid}")
    assert api.get(f"/api/activities/{aid}").status_code == 404


@pytest.mark.parametrize("path,data", [
    ("water", {"ml": "lots"}), ("water", {"ml": -5}), ("water", {"ml": "nan"}), ("food", {"name": "x", "meal": "lunch"}),
    ("sleep", {"start": "2026-03-20T07:00:00Z", "end": "2026-03-20T01:00:00Z"}), ("body", {}),
    ("activities", {"type": "run"}), ("habits", {"name": "", "kind": "check", "weekdays": 127}), ("water", [1])])
def test_bad_input_is_a_clear_400(api, path, data):
    res = api.post(f"/api/{path}", json=data)
    assert res.status_code == 400 and res.get_json()["error"]


# ---- who may see what ----

def test_people_are_separate(api):
    me, other = {"X-Remote-User-Id": "a"}, {"X-Remote-User-Id": "b"}
    aid = api.post("/api/activities", json={"type": "run", "minutes": 5}, headers=me).get_json()["id"]
    hid = api.post("/api/habits", json={"name": "Read", "kind": "check", "weekdays": 127}, headers=me).get_json()["id"]
    assert api.get(f"/api/activities/{aid}", headers=other).status_code == 404
    assert api.delete(f"/api/activities/{aid}", headers=other).status_code == 404
    assert api.post(f"/api/habits/{hid}/log", json={"value": 1}, headers=other).status_code == 404
    assert api.delete(f"/api/habits/{hid}", headers=other).status_code == 404
    assert api.get("/api/habits", headers=other).get_json()["habits"] == []


@pytest.fixture
def standalone(monkeypatch):
    monkeypatch.setattr(web, "DEV", False)
    monkeypatch.setattr(accounts, "_failed", {})


ANN = {"name": "Ann", "password": "correct horse"}


def test_home_assistant_headers_count_only_from_ingress(standalone, monkeypatch):
    h, proxy = {"X-Remote-User-Id": "a"}, {"REMOTE_ADDR": "172.30.32.2"}
    c = browser()
    assert c.get("/api/me", headers=h, environ_base=proxy).status_code == 401  # not running inside Home Assistant
    monkeypatch.setattr(accounts, "HA_APP", True)
    assert c.get("/api/me", headers=h).get_json() == {"error": "Please sign in.", "setup": False}
    assert c.post("/api/setup", json=ANN).status_code == 403
    assert c.get("/api/me", environ_base=proxy).status_code == 403
    assert c.get("/api/me", headers=h, environ_base=proxy).get_json()["in_ha"] is True


def test_setup_sign_in_and_out(standalone):
    c = browser()
    assert c.get("/").status_code == 200 and c.get("/api/day").status_code == 401
    assert c.get("/api/me").get_json()["setup"] is True
    assert "8 characters" in c.post("/api/setup", json={"name": "Ann", "password": "short"}).get_json()["error"]
    res = c.post("/api/setup", json=ANN)
    assert "HttpOnly" in res.headers["Set-Cookie"] and "SameSite=Lax" in res.headers["Set-Cookie"]
    me = c.get("/api/me").get_json()
    assert (me["name"], me["people"], me["phone"]["base"]) == ("Ann", [], "http://localhost:8098")
    other = browser()
    assert other.post("/api/setup", json={"name": "Eve", "password": "long enough"}).status_code == 403
    assert other.get("/api/me").get_json()["setup"] is False
    assert other.post("/api/login", json={**ANN, "password": "wrong"}).status_code == 400
    assert other.post("/api/login", json={**ANN, "name": "ann"}).status_code == 200  # case does not matter
    cookie = other.get_cookie("healthdash").value
    other.post("/api/logout")
    assert other.get("/api/me").status_code == 401
    other.set_cookie("healthdash", cookie)
    assert other.get("/api/me").status_code == 401  # signed out on the server, not just in the browser
    assert c.get("/api/me").status_code == 200


def test_guessing_passwords_is_slowed_down(standalone):
    c = browser()
    c.post("/api/setup", json=ANN)
    for _ in range(accounts.TRIES):
        assert "Wrong" in c.post("/api/login", json={**ANN, "password": "guess"}).get_json()["error"]
    assert "Too many" in c.post("/api/login", json=ANN).get_json()["error"]
    accounts._failed.clear()
    assert c.post("/api/login", json=ANN).status_code == 200


def test_managing_people(standalone):
    ann, bob = browser(), browser()
    ann.post("/api/setup", json=ANN)
    pid = ann.post("/api/people", json={"name": "Bob", "password": "bobs password"}).get_json()["id"]
    assert ann.post("/api/people", json={"name": "BOB", "password": "bobs password"}).status_code == 400
    assert bob.post("/api/login", json={"name": "Bob", "password": "bobs password"}).status_code == 200
    me = bob.get("/api/me").get_json()
    assert me["people"] is None
    bob.post("/api/water", json={"ml": 300})
    assert ann.get("/api/day").get_json()["water"] == []
    for call in (bob.post("/api/people", json={"name": "C", "password": "long enough"}), bob.delete("/api/people/1"),
                 bob.put("/api/people/1", json={"name": "Ann", "password": "taken over"})):
        assert call.status_code == 403
    assert ann.delete("/api/people/1").status_code == 400  # someone has to stay in charge
    ann.put(f"/api/people/{pid}", json={"name": "Bob", "password": "a new password"})
    assert bob.get("/api/me").status_code == 401  # a reset signs out everywhere
    bob.post("/api/login", json={"name": "Bob", "password": "a new password"})
    assert bob.put("/api/password", json={"name": "Bob", "old": "nope", "password": "third password"}).status_code == 400
    assert bob.put("/api/password", json={"name": "Rob", "old": "a new password", "password": "third password"}).status_code == 200
    assert bob.get("/api/me").get_json()["login"] == "Rob"
    assert ann.delete(f"/api/people/{pid}").status_code == 200
    assert bob.get("/api/me").status_code == 401
    with db.ro() as con:
        assert con.execute("SELECT COUNT(*) FROM water").fetchone()[0] == 0


def test_password_and_switching_inside_home_assistant(standalone, monkeypatch):
    monkeypatch.setattr(accounts, "HA_APP", True)
    inside = dict(REMOTE_ADDR="172.30.32.2", HTTP_X_INGRESS_PATH="/api/hassio_ingress/tok")
    ha = browser(HTTP_X_REMOTE_USER_ID="a", HTTP_X_REMOTE_USER_NAME="ann", **inside)
    raw = web.ui_app().test_client(use_cookies=False)
    raw.environ_base.update(HTTP_X_REMOTE_USER_ID="a", **inside)
    first = ha.get("/api/me").get_json()
    ha.put("/api/password", json=ANN)  # Home Assistant vouches, so no old password
    pid = ha.post("/api/people", json={"name": "Kid", "password": "kids password"}).get_json()["id"]
    direct = browser()
    direct.post("/api/login", json=ANN)
    assert direct.get("/api/me").get_json()["id"] == first["id"]  # one account, two ways in
    res = ha.post("/api/login", json={"name": "Kid", "password": "kids password"})
    assert "Path=/api/hassio_ingress/tok" in res.headers["Set-Cookie"]
    value = res.headers["Set-Cookie"].split("=", 1)[1].split(";")[0]
    as_kid = {"Cookie": f"healthdash={value}"}
    assert raw.get("/api/me", headers=as_kid).get_json()["id"] == pid
    # the next Home Assistant user on the same browser is themself, and the cookie is worthless outside
    assert raw.get("/api/me", headers={**as_kid, "X-Remote-User-Id": "b"}).get_json()["id"] not in (pid, first["id"])
    raw.environ_base.pop("HTTP_X_REMOTE_USER_ID")
    assert raw.get("/api/me", headers=as_kid, environ_base={"REMOTE_ADDR": "192.168.0.5"}).status_code == 401


def test_open_page_of_somebody_else_cannot_write(api):
    assert api.post("/api/water", json={"ml": 5}, headers={"X-Person": "999"}).status_code == 409


def test_sessions_expire(standalone):
    c = browser()
    c.post("/api/setup", json=ANN)
    with db.tx() as con:
        con.execute("UPDATE sessions SET seen=seen-91*86400")
    assert c.get("/api/me").status_code == 401


def test_upgrade_keeps_data_and_makes_the_first_person_admin(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "old.db"))
    with db.ro() as con:
        con.executescript(db.MIGRATIONS[0] + ";PRAGMA user_version=1;")
        con.executescript("INSERT INTO users VALUES (3,'abc','Ann','t1',0),(4,'def','Bob','t2',0);"
                          "INSERT INTO water (user_id,ext_id,source,day,ts,ml) VALUES (3,'x','manual','2026-03-20',0,250);")
    db.migrate()
    with db.ro() as con:
        assert [tuple(r) for r in con.execute("SELECT id,is_admin FROM users")] == [(3, 1), (4, 0)]
        assert con.execute("SELECT ml FROM water").fetchone()[0] == 250
        assert db.get_setting(con, 3, "goals")["carbs"] is None
    assert db.ensure_user("abc", "Ann")["id"] == 3
    assert db.ensure_user("new", "Cid")["is_admin"] == 0


def test_form_post_from_another_site_is_refused(api):
    assert api.post("/api/water", data="ml=5", content_type="text/plain").status_code == 415
    assert web.ui_app().test_client().post("/api/hevy/sync").status_code == 403


def test_health_from_the_phone(phone):
    """The sample is what the app sends: its own test (HealthReaderTest) makes sure of that."""
    with open(os.path.join(os.path.dirname(__file__), "health_connect.json"), encoding="utf-8") as f:
        sample = json.load(f)
    types = {k: len(v) for k, v in sample.items() if isinstance(v, list)}
    for _ in range(2):  # it sends the last week again every time
        out = phone("POST", "health", sample).get_json()
        assert out == {"stored": types, "skipped": 0} and len(types) == 18
    before, now = (phone("GET", f"day?date=2026-03-{d}").get_json() for d in (19, 20))
    assert (before["summary"]["steps"], now["summary"]["steps"]) == (8000, 1234)
    assert (now["last"]["weight"]["value"], now["summary"]["sleep_h"], now["summary"]["water_ml"]) == (80.5, 8, 250)
    assert [f["name"] for f in now["food"]] == ["Porridge"]
    run, = now["activities"]
    assert (run["type"], run["distance_m"], run["steps"], run["avg_hr"]) == ("run", 5000, 5200, 150)
    phone("POST", "health", {"deleted": [{"id": run_id["metadata"]["id"]} for run_id in sample["exercise"]]})
    assert phone("GET", "day?date=2026-03-20").get_json()["activities"] == []
    assert phone.port.post("/api/health", json=sample).status_code == 401
    assert phone.port.post("/hook/anything", json=sample).status_code == 404


def test_address_follows_the_port_set_in_home_assistant(phone, monkeypatch):
    def base():
        return phone.ann.get("/api/me").get_json()["phone"]["base"]
    phone.ann.put("/api/settings", json={"lan_url": base()})  # pressing Update without a change fixes nothing
    monkeypatch.setattr(web, "phone_port", lambda: 9123)
    assert base() == "http://localhost:9123"
    paired = phone.ann.post("/api/phones").get_json()
    assert paired["base"] == "http://localhost:9123" and "9123" in paired["link"]
    for entered, shown in (("http://10.0.0.5:8098", "http://10.0.0.5:9123"), ("http://[fd00::5]:8098", "http://[fd00::5]:9123"),
                           ("http://10.0.0.5:7000", "http://10.0.0.5:7000"), ("https://health.example.com", "https://health.example.com")):
        phone.ann.put("/api/settings", json={"lan_url": entered})
        assert base() == shown
    assert phone.ann.put("/api/settings", json={"lan_url": "http://x:99999"}).status_code == 400
    monkeypatch.setattr(web, "phone_port", lambda: None)
    assert "8098/tcp" in phone.ann.post("/api/phones").get_json()["error"]


def test_port_is_read_from_the_supervisor(monkeypatch):
    asked = []

    def supervisor(req, timeout):
        asked.append(req.full_url)
        if "/addons/" in req.full_url:
            raise OSError("gone")
        return io.BytesIO(json.dumps({"data": {"network": {"8098/tcp": 9123, "8099/tcp": None}}}).encode())
    monkeypatch.setattr(hass.urllib.request, "urlopen", supervisor)
    monkeypatch.setattr(hass, "_ports", None)
    assert [hass.published_port(p) for p in (8098, 8098, 8099)] == [9123, 9123, None]
    assert len(asked) == 2  # both names once, then remembered
    monkeypatch.setattr(hass, "_ports", None)
    monkeypatch.setattr(hass.urllib.request, "urlopen", lambda *a, **k: (_ for _ in ()).throw(OSError()))
    assert hass.published_port(8098) == 8098


# ---- Home Assistant sensors ----

def test_scale_ignores_other_people(user, monkeypatch):
    states = {"/states/sensor.scale": {"state": "58.2", "attributes": {"unit_of_measurement": "kg"}, "last_changed": "2026-03-20T06:00:00+00:00"},
              "/states/sensor.steps": {"state": "5000", "attributes": {"unit_of_measurement": "steps"}, "last_changed": "2026-03-19T20:59:00+00:00"}}
    monkeypatch.setattr(hass, "_api", states.__getitem__)
    with db.tx() as con:
        db.set_setting(con, user["id"], "ha_map", {"weight": "sensor.scale", "steps": "sensor.steps"})
    assert "by hand first" in hass.poll(user["id"])["weight"]
    with db.tx() as con:
        ingest.put_sample(con, user["id"], "weight", "m", "manual", 1773900000, "2026-03-19", 82)
    assert "Ignored" in hass.poll(user["id"])["weight"]
    states["/states/sensor.scale"].update(state="81.4")
    assert hass.poll(user["id"])["weight"] == "ok"
    assert day(user["id"], "2026-03-20")["weight"] == 81.4
    assert "steps" not in day(user["id"], "2026-03-20")  # yesterday's last value, seen after midnight
    assert day(user["id"], "2026-03-19")["steps"] == 5000


# ---- trends ----

def fill(uid, metric, values, last="2026-03-20"):
    """One value per day, the final one on `last`; None leaves a gap."""
    with db.tx() as con:
        for i, v in enumerate(reversed(values)):
            d = clock.shift(last, -i)
            if v is not None:
                ingest.put_sample(con, uid, metric, f"t:{d}", "test", clock.parse(d + "T12:00:00").timestamp(), d, v)


def card(api, key, days=7):
    return next((c for c in api.get(f"/api/trends?days={days}").get_json()["cards"] if c["key"] == key), None)


def test_trend_compares_periods_and_leaves_out_unfinished_today(user, api):
    fill(user["id"], "steps", [5000] * 7 + [10000] * 6 + [100])
    c = card(api, "steps")
    assert (c["average"], c["previous"], c["percent"], c["good"]) == (10000, 5000, 1, True)
    assert (c["goal_days"], c["count"]) == (6, 6)


def test_trend_is_not_compared_with_a_half_empty_past(user, api):
    fill(user["id"], "steps", [5000] * 10)
    assert "change" not in card(api, "steps") and card(api, "steps")["average"] == 5000
    fill(user["id"], "hrv", [40] + [None] * 6 + [50] * 7)  # one old reading is no baseline
    assert "change" not in card(api, "hrv")


def test_lower_resting_heart_rate_is_better_and_weight_follows_the_target(user, api):
    fill(user["id"], "resting_hr", [60] * 7 + [55] * 7)
    fill(user["id"], "weight", [80] * 7 + [79] * 7)
    assert card(api, "resting_hr")["good"] is True
    assert card(api, "weight")["good"] is None
    goals = {**db.DEFAULTS["goals"], "weight": 85}
    assert api.put("/api/settings", json={"goals": goals}).status_code == 200
    assert card(api, "weight")["good"] is False


def test_workouts_are_per_week_and_rest_days_count(user, api):
    fill(user["id"], "steps", [5000] * 14)  # tracking for exactly two weeks
    for d, minutes in (("2026-03-08", 30), ("2026-03-15", 60), ("2026-03-18", 60)):
        api.post("/api/activities", json={"type": "run", "minutes": minutes, "distance_km": minutes / 6, "at": d + "T08:00:00+02:00"})
    c = card(api, "active_min")
    assert (round(c["average"]), round(c["previous"])) == (120, 30)
    assert card(api, "run_pace")["average"] == pytest.approx(6)
    assert card(api, "swim_m") is None  # nothing to show, no empty card
    assert card(api, "active_min", "all")["average"] == pytest.approx(150 / 14 * 7)


def test_hidden_modules_leave_the_wall(user, api):
    fill(user["id"], "weight", [80] * 7)
    assert card(api, "weight")
    api.put("/api/settings", json={"modules": {"water": True, "food": True, "sleep": True, "body": False}})
    assert card(api, "weight") is None


def sleep_nights(uid, hours_by_day):
    with db.tx() as con:
        for d, h in hours_by_day.items():
            end = clock.parse(d + "T07:00:00").timestamp()
            con.execute("INSERT INTO sleep (user_id,ext_id,source,day,start_ts,end_ts) VALUES (?,?,'hc',?,?,?)",
                        (uid, d, d, end - h * 3600, end))


@pytest.mark.parametrize("effect,expected", [(0.8, ["workout_sleep"]), (0, [])])
def test_patterns_find_a_real_link_and_not_noise(user, api, effect, expected):
    rnd, nights = random.Random(5), {}
    for i in range(80):
        d = clock.shift("2026-03-20", -i)
        trained = i % 3 == 0
        if trained:
            api.post("/api/activities", json={"type": "run", "minutes": 40, "at": d + "T08:00:00+02:00"})
        if i:
            nights[clock.shift(d, 1)] = 7 + rnd.uniform(-.7, .7) + (effect if trained else 0)
    sleep_nights(user["id"], nights)
    p = api.get("/api/trends?days=90").get_json()["patterns"]
    assert [f["key"] for f in p["found"]] == expected and p["tested"] >= 1


def test_bedtime_before_midnight_is_negative(user, api):
    sleep_nights(user["id"], {clock.shift("2026-03-20", -i): 8 + (i % 2) for i in range(10)})
    t = api.get("/api/trends/sleep_h?days=30").get_json()
    assert t["points"][-1]["bed"] == -1 and t["points"][-1]["wake"] == 7
    assert t["wake"] == {"median": 7, "varies": 0} and t["bed"]["varies"] == .5


def test_detail_rolling_weekdays_months_and_pace(user, api):
    fill(user["id"], "weight", [90 - i * .1 for i in range(60)])
    t = api.get("/api/trends/weight?days=30").get_json()
    assert t["pace"] == pytest.approx(-.7)
    assert t["points"][0]["average"] == pytest.approx(90 - 27 * .1)  # the days before the period feed the average
    assert len(t["weekdays"]) == 7 and [m["day"] for m in t["months"]] == ["2026-01-01", "2026-02-01", "2026-03-01"]
    assert t["highest"]["value"] == pytest.approx(87) and t["lowest"]["day"] == "2026-03-20"


def test_trends_edge_cases(user, api):
    for days in (7, 365, "all"):
        assert api.get(f"/api/trends?days={days}").get_json()["cards"] == []
        for key in trends.METRICS:
            assert api.get(f"/api/trends/{key}?days={days}").get_json()["summary"] is None
    assert api.get("/api/trends/nope").status_code == 404
    assert api.get("/api/trends?days=x").status_code == 400
    fill(user["id"], "steps", [5000])  # first day: only today, which does not count yet
    assert card(api, "steps") is None


def test_latest_workout_is_the_last_one_not_a_rest_day(user, api):
    api.post("/api/activities", json={"type": "run", "minutes": 30, "distance_km": 5, "at": "2026-03-17T08:00:00+02:00"})
    c = card(api, "run_km", 30)
    assert (c["latest"], c["latest_day"]) == (5, "2026-03-17")


# ---- nutrition ----

ME = {"sex": "male", "birth": "1990-03-21", "height": 180, "weight": 80, "activity": "1.55", "formula": "mifflin",
      "aim": "keep"}


def plan(api, **changes):
    res = api.put("/api/nutrition", json={**ME, **changes})
    return res.get_json()["energy"] if res.status_code == 200 else res.get_json()["error"]


def test_bmr_and_maintenance(user, api):
    e = plan(api)
    assert e["age"] == 35  # the birthday is tomorrow
    assert e["bmr"] == 10 * 80 + 6.25 * 180 - 5 * 35 + 5 == 1755
    assert e["maintenance"] == pytest.approx(1755 * 1.55) and e["kcal"] == 2720
    assert plan(api, sex="female")["bmr"] == 1755 - 166
    assert plan(api, formula="katch", body_fat=20)["bmr"] == pytest.approx(370 + 21.6 * 64)


def test_plan_follows_aim_and_target(user, api):
    api.put("/api/settings", json={"goals": {"weight": 75}})
    e = plan(api, aim="lose", rate=.5)
    assert e["kcal"] == 2170 and e["weeks"] == 10 and not e["limited"]
    e = plan(api, aim="gain", rate=.25)
    assert e["kcal"] == 3000 and "weeks" not in e  # the target is the other way


def test_plan_has_safe_limits(user, api):
    e = plan(api, sex="female", height=160, weight=60, activity="1.2", aim="lose", rate=.5)
    assert e["kcal"] == 1200 and e["limited"] and 0 < e["rate"] < .5
    assert "slower" in plan(api, weight=80, aim="lose", rate=1)
    assert "healthy range" in plan(api, weight=55, aim="lose", rate=.25)
    assert "under 18" in plan(api, birth="2010-01-01")
    assert "body fat" in plan(api, formula="katch")
    with db.ro() as con:  # refused plans leave no trace
        assert nutrition.latest(con, user["id"], "weight")["value"] == 60


@pytest.mark.parametrize("change", [{"sex": ""}, {"birth": ""}, {"birth": "1990-13-01"}, {"height": 1.8},
                                    {"activity": "9"}, {"aim": "lose"}, {"weight": ""}, {"formula": None}])
def test_plan_bad_input(user, api, change):
    assert api.put("/api/nutrition", json={**ME, **change}).status_code == 400


def test_weight_is_only_stored_when_it_changed(user, api):
    fill(user["id"], "weight", [80.04])
    plan(api)
    with db.ro() as con:
        assert con.execute("SELECT COUNT(*) FROM samples").fetchone()[0] == 1
    plan(api, weight=79)
    assert day(user["id"], "2026-03-20")["weight"] in (79, 80.04)
    with db.ro() as con:
        assert con.execute("SELECT COUNT(*) FROM samples").fetchone()[0] == 2


def test_macro_goals_keep_the_other_goals(user, api):
    api.put("/api/settings", json={"goals": {"steps": 9000, "weight": 75}})
    api.put("/api/settings", json={"goals": {"kcal": 2100, "protein": 150, "carbs": 220, "fat": 68}})
    goals = api.get("/api/me").get_json()["goals"]
    assert (goals["steps"], goals["weight"], goals["protein"], goals["carbs"], goals["fat"]) == (9000, 75, 150, 220, 68)
    api.put("/api/settings", json={"goals": {"weight": ""}})
    assert api.get("/api/me").get_json()["goals"]["weight"] is None


def test_eaten_today_and_average_of_logged_days(user, api):
    for d, kcal in (("2026-03-17", 1800), ("2026-03-19", 2200), ("2026-03-20", 500)):
        api.post("/api/food", json={"name": "x", "meal": "lunch", "kcal": kcal, "protein": 50, "at": d + "T10:00:00Z"})
    v = api.get("/api/nutrition").get_json()
    assert v["today"]["kcal"] == 500 and v["average"]["kcal"] == 2000 and v["average_days"] == 2
    assert v["energy"] is None


def test_calories_are_a_minimum_when_gaining(user, api):
    for d in ("2026-03-18", "2026-03-19"):
        api.post("/api/food", json={"name": "x", "meal": "lunch", "kcal": 3000, "at": d + "T10:00:00Z"})
    assert card(api, "kcal")["goal_days"] == 0
    plan(api, aim="gain", rate=.25)
    assert card(api, "kcal")["goal_days"] == 2 and card(api, "kcal")["at_most"] is False


def test_versions_match():
    root = Path(__file__).parents[1]
    version = next(x for x in (root / "healthdash/config.yaml").read_text().splitlines() if x.startswith("version")).split('"')[1]
    assert f"ARG BUILD_VERSION={version}\n" in (root / "healthdash/Dockerfile").read_text()
    assert f"## {version}\n" in (root / "healthdash/CHANGELOG.md").read_text()


# ---- companion app ----

@pytest.fixture
def phone(standalone):
    """Ann's browser, and a function that calls the phone port with her paired token."""
    ann = browser()
    ann.post("/api/setup", json=ANN)
    port = web.hook_app().test_client()
    port.environ_base["HTTP_X_REQUESTED_WITH"] = "HealthDash"
    code = ann.post("/api/phones").get_json()["code"]
    paired = port.post("/api/pair", json={"code": code.lower(), "device": "Pixel"}).get_json()

    def call(method, path, json=None, entry=None, token=paired["token"]):
        return port.open(f"/api/{path}", method=method, json=json, headers={
            "Authorization": f"Bearer {token}", **({"X-Entry-Id": entry} if entry else {})})
    call.ann, call.port, call.code, call.token = ann, port, code, paired["token"]
    return call


def test_pairing_code_works_once_and_can_be_revoked(phone):
    assert phone("GET", "me").get_json()["name"] == "Ann"
    assert phone.port.post("/api/pair", json={"code": phone.code}).status_code == 400
    (row,) = phone.ann.get("/api/me").get_json()["phones"]
    assert row["device"] == "Pixel"
    phone.ann.delete(f"/api/phones/{row['id']}")
    assert phone("GET", "me").status_code == 401


def test_pairing_codes_expire_and_cannot_be_guessed(phone, monkeypatch):
    code = phone.ann.post("/api/phones").get_json()["code"]
    now = accounts.time.time()
    monkeypatch.setattr(accounts.time, "time", lambda: now + 601)
    assert phone.port.post("/api/pair", json={"code": code}).status_code == 400
    code = phone.ann.post("/api/phones").get_json()["code"]
    for _ in range(accounts.TRIES):
        phone.port.post("/api/pair", json={"code": "AAAA-AAAA"})
    assert "Too many" in phone.port.post("/api/pair", json={"code": code}).get_json()["error"]


def test_phone_port_gives_nothing_without_pairing(phone, user):
    port = phone.port
    for h in ({}, {"Authorization": "Bearer x"}, {"X-Remote-User-Id": "a"}, {"Authorization": f"Bearer {user['token']}"},
              {"Cookie": f"healthdash={phone.token}"}):
        assert port.get("/api/me", headers=h, environ_base={"REMOTE_ADDR": "172.30.32.2"}).status_code == 401
    for path in ("login", "setup"):
        assert port.post(f"/api/{path}", json=ANN).status_code == 401
    assert port.get("/").status_code == 404 and port.get("/static/app.js").status_code == 404
    assert port.get("/ping").headers["X-HealthDash"]
    cookie = phone.ann.get_cookie("healthdash").value  # a browser session is not a phone
    assert phone("GET", "me", token=cookie).status_code == 401


def test_phone_cannot_take_over_the_account(phone):
    for method, path in (("PUT", "password"), ("POST", "people"), ("DELETE", "people/2"), ("POST", "phones")):
        assert phone(method, path, json={"name": "x", "password": "long enough"}).status_code == 403
    assert phone("GET", "me").get_json()["people"] is None


def test_sending_an_entry_twice_stores_it_once(phone):
    at = "2026-03-20T08:00:00Z"
    entries = {"water": {"ml": 250, "at": at}, "food": {"name": "Egg", "meal": "lunch", "kcal": 80, "at": at},
               "activities": {"type": "run", "minutes": 30, "at": at}, "body": {"weight": 80, "body_fat": 20, "at": at},
               "sleep": {"start": "2026-03-19T21:00:00Z", "end": "2026-03-20T05:00:00Z"}}
    for i, (path, data) in enumerate(entries.items()):
        ids = [phone("POST", path, json=data, entry=f"0000000{i}-1111-4222-8333-444444444444") for _ in range(2)]
        assert [r.status_code for r in ids] == [200, 200] and ids[0].get_json() == ids[1].get_json()
    d = phone.ann.get("/api/day").get_json()
    assert [len(d[k]) for k in ("water", "food", "activities", "sleep")] == [1, 1, 1, 1]
    assert d["summary"]["weight"] == 80 and d["summary"]["water_ml"] == 250
    phone("POST", "water", json={"ml": 250, "at": at}, entry="99999999-1111-4222-8333-444444444444")
    phone("POST", "water", json={"ml": 250, "at": at}, entry="nonsense")
    assert phone("GET", "day").get_json()["summary"]["water_ml"] == 750


def test_new_password_disconnects_phones(phone):
    phone.ann.put("/api/password", json={**ANN, "old": ANN["password"], "password": "something new"})
    assert phone("GET", "me").status_code == 401
    assert phone.ann.get("/api/me").status_code == 200


def test_phone_unpairs_itself(phone):
    assert phone("POST", "unpair").status_code == 200
    assert phone("GET", "me").status_code == 401


def test_newest_change_wins(phone, monkeypatch):
    now = [1773990000.0]
    monkeypatch.setattr(web.time, "time", lambda: now[0])
    at = "2026-03-20T08:00:00Z"
    ann, port = phone.ann, phone.port

    def from_phone(method, path, json=None, ago=0):
        return port.open(f"/api/{path}", method=method, json=json,
                         headers={"Authorization": f"Bearer {phone.token}", "X-Made-Ago": str(ago)}).get_json()

    def water():
        return [w["ml"] for w in ann.get("/api/day").get_json()["water"]]
    rid = ann.post("/api/water", json={"ml": 100, "at": at}).get_json()["id"]
    ann.put(f"/api/water/{rid}", json={"ml": 200, "at": at})
    now[0] += 100
    assert from_phone("PUT", f"water/{rid}", {"ml": 300, "at": at}, ago=500)["kept"] is True
    assert from_phone("DELETE", f"water/{rid}", ago=500)["kept"] is True and water() == [200]
    from_phone("PUT", f"water/{rid}", {"ml": 300, "at": at}, ago=50)
    assert water() == [300]
    from_phone("DELETE", f"water/{rid}", ago=10)
    assert water() == []

    run = {"type": "run", "minutes": 30, "at": at}
    aid = ann.post("/api/activities", json=run).get_json()["id"]
    ann.put(f"/api/activities/{aid}", json={**run, "minutes": 40})
    assert from_phone("PUT", f"activities/{aid}", {**run, "minutes": 50}, ago=60)["kept"] is True
    assert ann.get(f"/api/activities/{aid}").get_json()["duration_s"] == 2400

    hid = ann.post("/api/habits", json={"name": "Read", "kind": "count", "target": 5, "weekdays": 127}).get_json()["id"]

    def value():
        return ann.get("/api/day").get_json()["habits"][0]["value"]
    ann.post(f"/api/habits/{hid}/log", json={"value": 4})
    ann.post(f"/api/habits/{hid}/log", json={"value": 0})
    from_phone("POST", f"habits/{hid}/log", {"value": 3}, ago=60)
    assert value() == 0  # cleared in the browser after that
    now[0] += 100
    from_phone("POST", f"habits/{hid}/log", {"value": 3}, ago=60)
    assert value() == 3


def test_snapshot_matches_the_single_pages(phone):
    phone.ann.post("/api/activities", json={"type": "run", "minutes": 30, "at": "2026-03-19T08:00:00Z"})
    phone.ann.post("/api/habits", json={"name": "Read", "kind": "check", "weekdays": 127})
    phone.ann.post("/api/food", json={"name": "Egg", "meal": "lunch", "kcal": 80})
    snap = phone("GET", "sync").get_json()
    assert len([k for k in snap if k.startswith("day:")]) == 30
    assert snap["day:2026-03-19"] == phone("GET", "day?date=2026-03-19").get_json()
    for path in ("habits", "nutrition", "food/recent", "trends?days=30", "training?days=30", "activities/1"):
        assert snap[path] == phone("GET", path).get_json(), path
    assert snap["me"]["name"] == "Ann" and snap["me"]["people"] is None


def test_pairing_page(phone):
    page = phone.port.get("/pair")
    assert page.status_code == 200 and b"pair.js" in page.data
    assert phone.port.get("/pair.js").status_code == 200
    code = phone.ann.post("/api/phones").get_json()["code"]
    assert phone.ann.get(f"/api/phones/qr.svg?code={code}").mimetype == "image/svg+xml"
    assert phone.ann.get("/api/phones/qr.svg?code=http://example.com").status_code == 404


def test_row_of_days_keeps_later_days(api, user):
    api.post("/api/habits", json={"name": "Read", "kind": "check", "weekdays": 127})
    api.post("/api/habits/1/log", json={"date": "2026-01-07", "value": 1})
    row = lambda d: [q["day"] for q in api.get(f"/api/day?date={d}").get_json()["strip"]]
    week = clock.days("2026-03-14", "2026-03-20")
    assert row("") == row("2026-03-17") == row("2026-03-14") == week
    assert row("2026-03-13") == clock.days("2026-03-10", "2026-03-16")
    strip = api.get("/api/day?date=2026-01-10").get_json()["strip"]
    assert (strip[0]["day"], strip[0]["done"], strip[-1]["day"]) == ("2026-01-07", 1, "2026-01-13")
