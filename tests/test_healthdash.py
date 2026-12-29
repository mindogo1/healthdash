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
from app import clock, db, hass, hevy, ingest, stats, trends, web  # noqa: E402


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
    return web.ui_app().test_client()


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


def test_automatic_habits_follow_data(user, api):
    habit(api, name="Steps", kind="auto", metric="steps", target=8000)
    send(user["id"], steps=[steps(9000, "2026-03-20T00:00:00+02:00", "2026-03-20T20:00:01.5+02:00")])
    h = only(api)
    assert h["done"] and h["value"] == 9000
    assert api.post(f"/api/habits/{h['id']}/log", json={"value": 1}).status_code == 400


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


def test_dashboard_only_answers_ingress(monkeypatch):
    monkeypatch.setattr(web, "DEV", False)
    c = web.ui_app().test_client()
    h = {"X-Remote-User-Id": "a"}
    assert c.get("/api/me", headers=h).status_code == 403
    assert c.get("/api/me", headers=h, environ_base={"REMOTE_ADDR": "172.30.32.2"}).status_code == 200
    assert c.get("/api/me", environ_base={"REMOTE_ADDR": "172.30.32.2"}).status_code == 403


def test_form_post_from_another_site_is_refused(api):
    assert api.post("/api/water", data="ml=5", content_type="text/plain").status_code == 415


def test_phone_endpoint(user, api):
    hook = web.hook_app().test_client()
    good = f"/hook/{user['token']}"
    data = {"timezone": "UTC", "weight": [{"kilograms": 80, "time": "2026-03-20T08:00:00Z"}]}
    assert hook.post("/hook/wrong", json=data).status_code == 404
    assert hook.post("/hook/ž", json=data).status_code == 404
    assert hook.post(good, json={**data, "test": True}).get_json()["test"] is True
    assert "weight" not in day(user["id"], "2026-03-20")  # test data is invented
    assert hook.post(good, json=data).get_json()["stored"] == {"weight": 1}
    assert hook.get("/api/me").status_code == 404
    api.post("/api/phone/token", json={})
    assert hook.post(good, json=data).status_code == 404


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
