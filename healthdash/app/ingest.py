"""Health data that the companion app read from Android's Health Connect (this is how Samsung Health arrives).

What the app sends overlaps and repeats, so every write is an upsert.
"""
import logging
import time

from . import activities, clock, db

log = logging.getLogger("healthdash.ingest")

# payload key: (our metric, value field). Totals are summed over a day, readings are not.
TOTALS = {
    "steps": ("steps", "count"), "distance": ("distance", "meters"),
    "active_calories": ("active_kcal", "calories"), "total_calories": ("total_kcal", "calories"),
}
READINGS = {
    "heart_rate": ("heart_rate", "bpm"), "heart_rate_variability": ("hrv", "rmssd_millis"),
    "resting_heart_rate": ("resting_hr", "bpm"), "oxygen_saturation": ("spo2", "percentage"),
    "respiratory_rate": ("respiratory_rate", "rate"), "weight": ("weight", "kilograms"),
    "body_fat": ("body_fat", "percentage"), "lean_body_mass": ("lean_mass", "kilograms"),
    "vo2_max": ("vo2_max", "ml_per_kg_per_min"), "skin_temperature": ("skin_temp_delta", "delta_celsius"),
}
STAGES = {"1": "awake_s", "7": "awake_s", "3": "awake_s", "2": "light_s", "4": "light_s",
          "5": "deep_s", "6": "rem_s"}

# What came from Samsung's own export instead (samsung.py): the start of ext_id, and the origin of samples.
MARK = "samsung"
IMPORTED = "substr(ext_id,1,8)='samsung:'"

UPSERT = ("INSERT INTO samples (user_id,type,key,ext_id,origin,ts,day,value,lo,hi) VALUES (?,?,?,?,?,?,?,?,?,?) "
          "ON CONFLICT(user_id,type,key) DO UPDATE SET ts=excluded.ts, day=excluded.day, value=excluded.value, "
          "lo=excluded.lo, hi=excluded.hi, origin=excluded.origin, ext_id=excluded.ext_id")


def put_sample(con, uid, metric, key, origin, ts, day, value, lo=None, hi=None, ext_id="", keep_wider=False):
    con.execute(UPSERT + (" WHERE excluded.ts <= samples.ts" if keep_wider else ""),
                (uid, metric, key, ext_id, origin, ts, day, float(value), lo, hi))


def _total(con, uid, metric, rec, value, when):
    start, day = when(rec["start_time"])
    end, _ = when(rec["end_time"])
    meta = rec.get("metadata") or {}
    if meta.get("id"):
        put_sample(con, uid, metric, meta["id"], meta.get("data_origin") or "unknown", start, day, value,
                   ext_id=meta["id"])
    elif start % 60 == 0 and (end - start) % 60 == 0 and 0 < end - start <= 12 * 3600:
        put_sample(con, uid, metric, f"bucket:{start:.0f}", "buckets", start, day, value)
    else:
        # A total for one calendar day. The phone clips the oldest day to its 48-hour window and
        # sends that part with a later start, which must not replace the full total we have.
        put_sample(con, uid, metric, f"daily:{day}", "daily", start, day, value, keep_wider=True)


def _sleep(con, uid, rec, when):
    end, day = when(rec["session_end_time"])
    start = end - float(rec["duration_seconds"])
    meta = rec.get("metadata") or {}
    stages = {}
    for s in rec.get("stages") or []:
        col = STAGES.get(str(s.get("stage")))
        if col:
            stages[col] = stages.get(col, 0) + float(s["duration_seconds"])
    con.execute(
        "INSERT INTO sleep (user_id,ext_id,source,day,start_ts,end_ts,deep_s,rem_s,light_s,awake_s) "
        "VALUES (?,?,?,?,?,?,?,?,?,?) ON CONFLICT(user_id,ext_id) DO UPDATE SET day=excluded.day, "
        "start_ts=excluded.start_ts, end_ts=excluded.end_ts, deep_s=excluded.deep_s, rem_s=excluded.rem_s, "
        "light_s=excluded.light_s, awake_s=excluded.awake_s",
        (uid, meta.get("id") or f"hc:{end:.0f}", "hc", day, start, end,
         *(stages.get(c, 0 if stages else None) for c in ("deep_s", "rem_s", "light_s", "awake_s"))))


def _exercise(con, uid, rec, when):
    start, day = when(rec["start_time"])
    try:
        kind, name = activities.HC_TYPES.get(int(rec.get("type", 0)), ("other", "Workout"))
    except ValueError:
        kind, name = "other", "Workout"
    meta = rec.get("metadata") or {}
    activities.upsert(
        con, uid, "hc", meta.get("id") or f"{start:.0f}:{rec.get('type')}",
        type=kind, title=(rec.get("title") or name)[:200], start_ts=start, day=day,
        duration_s=float(rec["duration_seconds"]), distance_m=rec.get("distance_meters"),
        steps=rec.get("steps"), avg_hr=rec.get("avg_heart_rate_bpm"), max_hr=rec.get("max_heart_rate_bpm"))
    return day


def drop_copies(con, uid):
    """What Health Connect delivers replaces the imported copy of it. Only for what is added up or listed: of steps the
    best source counts, and workouts know their duplicates."""
    # Water logged here that the phone passed on to Samsung Health, and that came back as Samsung's.
    con.execute("DELETE FROM water WHERE user_id=? AND source='hc' AND EXISTS (SELECT 1 FROM water m WHERE m.user_id="
                "water.user_id AND m.source='manual' AND m.day BETWEEN date(water.day,'-1 day') AND date(water.day,'+1 day') "
                "AND ABS(m.ts-water.ts)<=60 AND ABS(m.ml-water.ml)<1)", (uid,))
    for table in ("water", "food"):
        con.execute(f"DELETE FROM {table} WHERE user_id=? AND {IMPORTED} AND day IN "
                    f"(SELECT day FROM {table} WHERE user_id=? AND source='hc' AND NOT {IMPORTED})", (uid, uid))
    con.execute("DELETE FROM sleep WHERE id IN (SELECT a.id FROM sleep a JOIN sleep b ON b.user_id=a.user_id "
                "AND b.day BETWEEN date(a.day,'-1 day') AND date(a.day,'+1 day') AND b.source='hc' "
                "AND substr(b.ext_id,1,8)!='samsung:' AND b.start_ts<a.end_ts AND b.end_ts>a.start_ts "
                "WHERE a.user_id=? AND substr(a.ext_id,1,8)='samsung:')", (uid,))


def ingest(uid, payload):
    """Store one payload and return counts per type."""
    zoned = payload.get("timezone") not in (None, "UTC")

    def when(text):
        dt = clock.parse(text)
        ts = dt.timestamp()
        # With local timestamps the phone's own calendar day is right, also when travelling.
        return ts, dt.date().isoformat() if zoned else clock.day_of(ts)

    counts, skipped, workout_days = {}, 0, []
    with db.tx() as con:
        for key, records in payload.items():
            if not isinstance(records, list):
                continue
            for rec in records:
                try:
                    if key in TOTALS:
                        metric, field = TOTALS[key]
                        _total(con, uid, metric, rec, rec[field], when)
                    elif key in READINGS:
                        metric, field = READINGS[key]
                        ts, day = when(rec["time"])
                        meta = rec.get("metadata") or {}
                        bucket = "avg" in rec or "avg_delta_celsius" in rec
                        rid = "" if bucket else meta.get("id", "")
                        put_sample(con, uid, metric, f"{rid or 'at'}:{ts:.3f}",
                                   meta.get("data_origin") or "unknown", ts, day, rec[field],
                                   rec.get("min", rec.get("min_delta_celsius")),
                                   rec.get("max", rec.get("max_delta_celsius")), ext_id=rid)
                    elif key == "sleep":
                        _sleep(con, uid, rec, when)
                    elif key == "exercise":
                        workout_days.append(_exercise(con, uid, rec, when))
                    elif key == "hydration":
                        ts, day = when(rec["start_time"])
                        rid = (rec.get("metadata") or {}).get("id") or f"hc:{ts:.0f}"
                        con.execute("INSERT INTO water (user_id,ext_id,source,day,ts,ml) VALUES (?,?,'hc',?,?,?) "
                                    "ON CONFLICT(user_id,ext_id) DO UPDATE SET ml=excluded.ml, ts=excluded.ts, "
                                    "day=excluded.day", (uid, rid, day, ts, float(rec["liters"]) * 1000))
                    elif key == "nutrition":
                        ts, day = when(rec["start_time"])
                        meal = rec.get("meal_type") or "snack"
                        rid = (rec.get("metadata") or {}).get("id") or f"hc:{ts:.0f}:{meal}:{rec.get('name', '')}"
                        con.execute(
                            "INSERT INTO food (user_id,ext_id,source,day,ts,meal,name,kcal,protein,carbs,fat) "
                            "VALUES (?,?,'hc',?,?,?,?,?,?,?,?) ON CONFLICT(user_id,ext_id) DO UPDATE SET "
                            "day=excluded.day, ts=excluded.ts, meal=excluded.meal, name=excluded.name, "
                            "kcal=excluded.kcal, protein=excluded.protein, carbs=excluded.carbs, fat=excluded.fat",
                            (uid, rid, day, ts, meal, rec.get("name") or meal.capitalize(),
                             rec.get("calories") or 0, rec.get("protein_grams"), rec.get("carbs_grams"),
                             rec.get("fat_grams")))
                    elif key == "deleted":
                        rid = rec["id"]
                        con.execute("DELETE FROM samples WHERE user_id=? AND ext_id=? AND ext_id!=''", (uid, rid))
                        for row in con.execute("SELECT day FROM activities WHERE user_id=? AND source='hc' "
                                               "AND ext_id=?", (uid, rid)).fetchall():
                            workout_days.append(row["day"])
                        con.execute("DELETE FROM activities WHERE user_id=? AND source='hc' AND ext_id=?", (uid, rid))
                        for table in ("sleep", "water", "food"):
                            con.execute(f"DELETE FROM {table} WHERE user_id=? AND source='hc' AND ext_id=?", (uid, rid))
                    else:
                        continue
                    counts[key] = counts.get(key, 0) + 1
                except (KeyError, TypeError, ValueError, AttributeError) as err:
                    # One odd record must not make the phone resend the whole batch for ever.
                    skipped += 1
                    if skipped <= 3:
                        log.warning("Skipped a %s record: %s: %s", key, type(err).__name__, err)
        if workout_days:
            activities.mark_duplicates(con, uid, min(workout_days), max(workout_days))
        drop_copies(con, uid)
        db.set_setting(con, uid, "hc_status", {"at": time.time(), "counts": counts, "skipped": skipped,
                                               "app_version": str(payload.get("app_version", ""))[:40]})
    return {"stored": counts, "skipped": skipped}
