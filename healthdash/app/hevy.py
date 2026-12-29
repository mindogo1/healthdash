"""Hevy sync through the official API (needs a Hevy Pro API key)."""
import json
import logging
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone

from . import activities, clock, db, ingest

log = logging.getLogger("healthdash.hevy")
BASE = os.environ.get("HEVY_BASE", "https://api.hevyapp.com")


class HevyError(Exception):
    pass


def _get(key, path, **params):
    url = f"{BASE}{path}?{urllib.parse.urlencode(params)}"
    req = urllib.request.Request(url, headers={"api-key": key, "Accept": "application/json"})
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, timeout=30) as res:
                return json.load(res)
        except urllib.error.HTTPError as err:
            if err.code in (401, 403):
                raise HevyError("Hevy rejected the API key. Check it, and that Hevy Pro is active.") from None
            if err.code == 404:
                return None
            if err.code not in (429, 500, 502, 503, 504) or attempt == 2:
                raise HevyError(f"Hevy answered with an error (HTTP {err.code}).") from None
        except (urllib.error.URLError, TimeoutError, ValueError) as err:
            if attempt == 2:
                raise HevyError(f"Could not reach Hevy: {getattr(err, 'reason', err)}") from None
        time.sleep(2 ** attempt * 2)


def _pages(key, path, field, size, **params):
    page = 1
    while True:
        data = _get(key, path, page=page, pageSize=size, **params)
        if not data:
            return
        yield from data.get(field) or []
        if page >= (data.get("page_count") or 0):
            return
        page += 1


def check_key(key):
    if _get(key, "/v1/workouts/count") is None:
        raise HevyError("Hevy did not recognise this account.")


def _kind(exercises):
    """Hevy has no workout type. A session without a single rep is cardio, named by its exercises."""
    if any(s.get("reps") for e in exercises for s in e.get("sets") or []) or not exercises:
        return "strength"
    names = " ".join(e.get("title") or "" for e in exercises).lower()
    for word, kind in (("swim", "swim"), ("run", "run"), ("treadmill", "run"), ("cycl", "ride"), ("bike", "ride"),
                       ("row", "row"), ("walk", "walk"), ("hik", "hike"), ("yoga", "yoga"), ("stretch", "yoga")):
        if word in names:
            return kind
    return "cardio" if any(s.get("distance_meters") for e in exercises for s in e.get("sets") or []) else "strength"


def _store_workout(con, uid, w):
    start, end = clock.parse(w["start_time"]).timestamp(), clock.parse(w["end_time"]).timestamp()
    exercises = w.get("exercises") or []
    distance = sum(s.get("distance_meters") or 0 for e in exercises for s in e.get("sets") or [])
    day = clock.day_of(start)
    aid = activities.upsert(con, uid, "hevy", w["id"], type=_kind(exercises), title=w.get("title") or "Workout",
                            start_ts=start, day=day, duration_s=max(0, end - start),
                            distance_m=distance or None, notes=w.get("description") or "")
    con.execute("DELETE FROM sets WHERE activity_id=?", (aid,))
    con.executemany(
        "INSERT INTO sets VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        [(aid, i, j, e.get("title") or "Exercise", e.get("exercise_template_id"), s.get("type") or "normal",
          s.get("weight_kg"), s.get("reps"), s.get("distance_meters"), s.get("duration_seconds"), s.get("rpe"))
         for i, e in enumerate(exercises) for j, s in enumerate(e.get("sets") or [])])
    return day


def sync(uid):
    """Fetch everything that changed since the last good sync."""
    with db.ro() as con:
        key = db.get_setting(con, uid, "hevy_key")
        cursor = db.get_setting(con, uid, "hevy_cursor") or "1970-01-01T00:00:00Z"
        templates_at = db.get_setting(con, uid, "hevy_templates_at") or 0
    if not key:
        return None
    # Overlap a little, so a workout saved while we were reading is not missed.
    started = datetime.fromtimestamp(time.time() - 600, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    try:
        events = list(_pages(key, "/v1/workouts/events", "events", 10, since=cursor))
        body = list(_pages(key, "/v1/body_measurements", "body_measurements", 10))
        templates = []
        if time.time() - templates_at > 7 * 86400:
            templates = list(_pages(key, "/v1/exercise_templates", "exercise_templates", 100))
        updated = deleted = 0
        with db.tx() as con:
            if db.get_setting(con, uid, "hevy_key") != key:
                return None  # disconnected or replaced while we were reading
            touched = []
            for ev in events:
                if ev.get("type") == "deleted":
                    touched += [r["day"] for r in con.execute(
                        "SELECT day FROM activities WHERE user_id=? AND source='hevy' AND ext_id=?", (uid, ev["id"]))]
                    con.execute("DELETE FROM activities WHERE user_id=? AND source='hevy' AND ext_id=?",
                                (uid, ev["id"]))
                    deleted += 1
                elif ev.get("workout"):
                    touched.append(_store_workout(con, uid, ev["workout"]))
                    updated += 1
            if touched:
                activities.mark_duplicates(con, uid, min(touched), max(touched))
            for m in body:
                noon = clock.parse(m["date"][:10] + "T12:00:00").timestamp()
                for field, metric in (("weight_kg", "weight"), ("fat_percent", "body_fat")):
                    if m.get(field):
                        ingest.put_sample(con, uid, metric, f"hevy:{m['date'][:10]}", "hevy", noon,
                                          m["date"][:10], m[field])
            con.executemany("INSERT INTO exercise_templates VALUES (?,?,?,?) ON CONFLICT DO UPDATE SET "
                            "title=excluded.title, muscle=excluded.muscle",
                            [(uid, t["id"], t.get("title") or "", t.get("primary_muscle_group") or "other")
                             for t in templates])
            if templates:
                db.set_setting(con, uid, "hevy_templates_at", time.time())
            db.set_setting(con, uid, "hevy_cursor", started)
            status = {"ok": True, "at": time.time(), "updated": updated, "deleted": deleted}
            db.set_setting(con, uid, "hevy_status", status)
        return status
    except (HevyError, KeyError, TypeError, ValueError) as err:
        message = str(err) if isinstance(err, HevyError) else f"Unexpected data from Hevy ({type(err).__name__}: {err})"
        log.warning("Hevy sync failed: %s", message)
        status = {"ok": False, "at": time.time(), "error": message}
        with db.tx() as con:
            db.set_setting(con, uid, "hevy_status", status)
        return status
