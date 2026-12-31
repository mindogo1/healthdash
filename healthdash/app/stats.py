"""Day summaries, habit progress and strength numbers. Read-only."""
import json

from . import activities, clock

TOTALS = ("steps", "distance", "floors", "active_kcal", "total_kcal")
AVERAGES = ("heart_rate", "resting_hr", "hrv", "spo2", "respiratory_rate", "skin_temp_delta")
LATEST = ("weight", "body_fat", "lean_mass", "vo2_max")

# What an automatic habit can follow: key: (label, unit)
AUTO = {
    "steps": ("Steps", "steps"), "distance_km": ("Distance walked", "km"), "active_min": ("Workout minutes", "min"),
    "workouts": ("Any workout", "sessions"), "strength": ("Strength workout", "sessions"),
    "run_km": ("Running distance", "km"), "swim_m": ("Swimming distance", "m"), "ride_km": ("Cycling distance", "km"),
    "sleep_h": ("Sleep", "h"), "water_ml": ("Water", "ml"), "kcal": ("Calories eaten", "kcal"),
    "protein": ("Protein", "g"),
}
# One kind of workout, by the name its source gives it: "did:stretching" counts sessions, "min:stretching" minutes.
BY_NAME = {"did": "sessions", "min": "min"}
MAX_NAMES = 60


def auto(con, uid):
    """AUTO, and the workouts this person does or has a habit for."""
    names, used = {}, []
    for r in con.execute("SELECT title,COUNT(*) AS n FROM activities a WHERE a.user_id=? AND a.hidden=0 AND trim(title)!='' "
                         "GROUP BY title ORDER BY n DESC,title", (uid,)):
        names.setdefault(_plain(r["title"]), r["title"].strip())
    for r in con.execute("SELECT metric FROM habits WHERE user_id=? AND metric LIKE '___:%'", (uid,)):
        used.append(r["metric"][4:])
    keep = dict.fromkeys([*used, *list(names)[:MAX_NAMES]])
    out = dict(AUTO)
    for key in sorted(keep):
        label = names.get(key) or key.capitalize()
        out[f"did:{key}"] = (label, BY_NAME["did"])
        out[f"min:{key}"] = (f"{label}, minutes", BY_NAME["min"])
    return out


def _plain(name):
    return " ".join(name.split()).casefold()


def _by_name(con, uid, d0, d1):
    """{"did:stretching": {day: sessions}, "min:stretching": {day: minutes}, ...}. A session recorded by two apps
    counts once, under the names of both."""
    out = {}
    for r in con.execute(
            "SELECT a.day,a.duration_s,a.title,(SELECT json_group_array(d.title) FROM activities d WHERE d.dup_of=a.id) "
            f"AS others FROM activities a WHERE {activities.VISIBLE} AND a.day BETWEEN ? AND ?", (uid, d0, d1)):
        for name in {_plain(t) for t in (r["title"], *json.loads(r["others"]))} - {""}:
            for key, amount in ((f"did:{name}", 1), (f"min:{name}", r["duration_s"] / 60)):
                days = out.setdefault(key, {})
                days[r["day"]] = days.get(r["day"], 0) + amount
    return out


def _nights(rows):
    """Total sleep per day. Two apps can record the same night, so overlapping sessions count once."""
    by_day = {}
    for r in sorted(rows, key=lambda r: (r["deep_s"] is None, -(r["end_ts"] - r["start_ts"]))):
        kept = by_day.setdefault(r["day"], [])
        if all(r["end_ts"] <= k["start_ts"] or r["start_ts"] >= k["end_ts"] for k in kept):
            kept.append(r)
    return by_day


def _resting(con, uid, nights):
    """The lowest steady half hour of a night's heart rate, or None if less than three hours were measured.

    Samsung Health keeps its own resting heart rate to itself. The lowest single value would be a dip or a slip of the
    sensor, and a day without a night would give the pulse of somebody sitting."""
    parts = {}
    for n in nights:
        parts.update(con.execute(
            "SELECT CAST(ts/900 AS INTEGER),AVG(value) FROM samples WHERE user_id=? AND type='heart_rate' "
            "AND ts>=? AND ts<? GROUP BY 1", (uid, n["start_ts"], n["end_ts"])).fetchall())
    if len(parts) < 12:
        return None
    return min(((v + parts[t + 1]) / 2 for t, v in parts.items() if t + 1 in parts), default=None)


def daily(con, uid, d0, d1, all_day_hr=True):
    """One dict per day. All-day heart rate is up to 1440 rows a day, so skip it where it is not shown."""
    out = {d: {"day": d, "active_min": 0, "workouts": 0, "strength": 0, "run_km": 0, "swim_m": 0, "ride_km": 0,
               "volume_kg": 0}
           for d in clock.days(d0, d1)}
    span = (uid, d0, d1)

    marks = ",".join("?" * len(TOTALS))
    # The phone, the watch and Home Assistant can each report the same steps: take the best source.
    for r in con.execute(
            f"SELECT day,type,MAX(total) AS v FROM (SELECT day,type,origin,SUM(value) AS total FROM samples "
            f"WHERE user_id=? AND day BETWEEN ? AND ? AND type IN ({marks}) GROUP BY day,type,origin) "
            "GROUP BY day,type", (*span, *TOTALS)):
        out[r["day"]][r["type"]] = r["v"]
    averages = [t for t in AVERAGES if all_day_hr or t != "heart_rate"]
    marks = ",".join("?" * len(averages))
    for r in con.execute(
            f"SELECT day,type,AVG(value) AS v,MIN(COALESCE(lo,value)) AS lo,MAX(COALESCE(hi,value)) AS hi FROM samples "
            f"WHERE user_id=? AND day BETWEEN ? AND ? AND type IN ({marks}) GROUP BY day,type", (*span, *averages)):
        out[r["day"]][r["type"]] = r["v"]
        if r["type"] == "heart_rate":
            out[r["day"]].update(hr_min=r["lo"], hr_max=r["hi"])
    marks = ",".join("?" * len(LATEST))
    for r in con.execute(  # SQLite takes bare columns from the row that holds MAX(ts)
            f"SELECT day,type,value,MAX(ts) FROM samples WHERE user_id=? AND day BETWEEN ? AND ? "
            f"AND type IN ({marks}) GROUP BY day,type", (*span, *LATEST)):
        out[r["day"]][r["type"]] = r["value"]

    for day, nights in _nights(con.execute(
            "SELECT * FROM sleep WHERE user_id=? AND day BETWEEN ? AND ?", span).fetchall()).items():
        awake = sum(n["awake_s"] or 0 for n in nights)
        d = out[day]
        d["sleep_h"] = (sum(n["end_ts"] - n["start_ts"] for n in nights) - awake) / 3600
        d["awake_h"] = awake / 3600
        if any(n["deep_s"] is not None for n in nights):
            for part in ("deep", "rem", "light"):
                d[part + "_h"] = sum(n[part + "_s"] or 0 for n in nights) / 3600
        if d.get("resting_hr") is None and (estimate := _resting(con, uid, nights)):
            d.update(resting_hr=estimate, resting_hr_estimated=True)
    for r in con.execute("SELECT day,SUM(ml) AS v FROM water WHERE user_id=? AND day BETWEEN ? AND ? GROUP BY day", span):
        out[r["day"]]["water_ml"] = r["v"]
    for r in con.execute("SELECT day,SUM(kcal) AS kcal,SUM(protein) AS protein,SUM(carbs) AS carbs,SUM(fat) AS fat "
                         "FROM food WHERE user_id=? AND day BETWEEN ? AND ? GROUP BY day", span):
        out[r["day"]].update({k: r[k] for k in ("kcal", "protein", "carbs", "fat")})

    for a in activities.fetch(con, uid, "AND a.day BETWEEN ? AND ?", (d0, d1)):
        d = out[a["day"]]
        d["workouts"] += 1
        d["active_min"] += a["duration_s"] / 60
        d["volume_kg"] += a["volume_kg"] or 0
        dist = a["distance_m"] or 0
        if dist and a["duration_s"] and a["type"] in ("run", "swim"):
            timed = d.setdefault("_" + a["type"], [0, 0])
            timed[0] += a["duration_s"] / 60
            timed[1] += dist
        if a["type"] == "strength":
            d["strength"] += 1
        elif a["type"] == "run":
            d["run_km"] += dist / 1000
        elif a["type"] == "ride":
            d["ride_km"] += dist / 1000
        elif a["type"] == "swim":
            d["swim_m"] += dist
    for d in out.values():
        if d.get("distance") is not None:
            d["distance_km"] = d["distance"] / 1000
        for kind, name, unit in (("_run", "run_pace", 1000), ("_swim", "swim_pace", 100)):
            if kind in d:
                minutes, metres = d.pop(kind)
                d[name] = minutes / metres * unit
    return out


# ---- habits ----

def _done(h, value):
    if value is None:
        return False
    if h["at_most"]:
        return 0 < value <= h["target"]
    return value >= h["target"] - 1e-9 and value > 0


def _progress(h, done, today, start):
    """Streaks and completion rate from the days it was done."""
    first = max(min([h["created_day"], *done]), start)
    streak = best = 0
    if h["per_week"]:
        unit, week, last = "week", clock.monday(first), clock.monday(today)
        weeks = []
        while week <= last:
            weeks.append(sum(clock.shift(week, i) in done for i in range(7)) >= h["per_week"])
            week = clock.shift(week, 7)
        steps = weeks
    else:
        unit = "day"
        steps = [d in done for d in clock.days(first, today) if h["weekdays"] >> clock.weekday(d) & 1]
        if not h["weekdays"] >> clock.weekday(today) & 1:
            steps.append(False)  # nothing due today, so nothing is pending either: drop it below
    for i, ok in enumerate(steps):
        pending = i == len(steps) - 1 and not ok  # the current day or week can still be finished
        if not pending:
            streak = streak + 1 if ok else 0
            best = max(best, streak)
    since = max(first, clock.shift(today, -29))
    window = clock.days(since, today)
    if h["per_week"]:
        due = max(1, round(h["per_week"] * len(window) / 7))
    else:
        due = sum(h["weekdays"] >> clock.weekday(d) & 1 for d in window
                  if d != today or d in done)
    hits = sum(d in done for d in window if h["per_week"] or h["weekdays"] >> clock.weekday(d) & 1)
    week0 = clock.monday(today)
    return {"streak": streak, "best": best, "unit_streak": unit,
            "rate": min(1, hits / due) if due else None,
            "week_done": sum(clock.shift(week0, i) in done for i in range(7))}


def habits(con, uid, day, history=182, archived=False):
    """Every habit with its value on `day`, its recent history and its streaks."""
    rows = [dict(r) for r in con.execute(
        "SELECT * FROM habits WHERE user_id=? AND archived<=? ORDER BY archived,sort,id", (uid, int(archived)))]
    today = clock.today()
    start = min(clock.monday(clock.shift(today, -history)), clock.shift(day, -6))
    follows = {h["metric"] for h in rows if h["kind"] == "auto"}
    data = daily(con, uid, start, max(today, day), all_day_hr=False) if follows & AUTO.keys() else {}
    named = _by_name(con, uid, start, max(today, day)) if follows - AUTO.keys() else {}
    for h in rows:
        if h["kind"] == "auto" and h["metric"] not in AUTO:
            values = named.get(h["metric"], {})
        elif h["kind"] == "auto":
            values = {d: v.get(h["metric"]) for d, v in data.items() if v.get(h["metric"])}
        else:
            values = {r["day"]: r["value"] for r in con.execute(
                "SELECT day,value FROM habit_logs WHERE habit_id=? AND day>=? AND value!=0", (h["id"], start))}
        by_hand = {r["day"] for r in con.execute(
            "SELECT day FROM habit_logs WHERE habit_id=? AND day>=? AND hand=1", (h["id"], start))
            } if h["kind"] == "auto" and not h["at_most"] else set()
        done = {d for d, v in values.items() if _done(h, v)}
        h["marked"] = day in by_hand - done  # done only because the person says so
        done |= by_hand
        h["remind"] = json.loads(h["remind"]) if h["remind"] else None
        h["value"] = values.get(day) or 0
        h["done"] = day in done
        h["due"] = bool(h["per_week"]) or bool(h["weekdays"] >> clock.weekday(day) & 1)
        h["history"] = {d: [round(values.get(d) or 0, 2), d in done] for d in values.keys() | done}
        h.update(_progress(h, {d for d in done if d <= today}, today, start))
    return rows


# ---- strength ----

def strength(con, uid, d0, d1):
    span = (uid, d0, d1)
    working = f"FROM sets s JOIN activities a ON a.id=s.activity_id WHERE {activities.VISIBLE} AND s.kind!='warmup'"
    muscles = [dict(r) for r in con.execute(
        "SELECT COALESCE(t.muscle,'other') AS muscle, COUNT(*) AS sets "
        "FROM sets s JOIN activities a ON a.id=s.activity_id "
        "LEFT JOIN exercise_templates t ON t.user_id=a.user_id AND t.id=s.template_id "
        f"WHERE {activities.VISIBLE} AND s.kind!='warmup' AND a.day BETWEEN ? AND ? "
        "GROUP BY 1 ORDER BY sets DESC", span)]
    # Epley estimate; above 12 reps it stops meaning much.
    lifts = [dict(r) for r in con.execute(
        "SELECT s.exercise, COUNT(DISTINCT a.id) AS sessions, MAX(s.weight_kg) AS best_weight, "
        "MAX(CASE WHEN s.reps=1 THEN s.weight_kg WHEN s.reps BETWEEN 2 AND 12 THEN s.weight_kg*(1+s.reps/30.0) END) AS e1rm, "
        f"MAX(a.day) AS last_day {working} AND s.weight_kg>0 GROUP BY s.exercise ORDER BY sessions DESC, s.exercise", (uid,))]
    return {"muscles": muscles, "lifts": lifts}


def lift_history(con, uid, exercise):
    return [dict(r) for r in con.execute(
        "SELECT a.day, MAX(s.weight_kg) AS weight, "
        "MAX(CASE WHEN s.reps=1 THEN s.weight_kg WHEN s.reps BETWEEN 2 AND 12 THEN s.weight_kg*(1+s.reps/30.0) END) AS e1rm, "
        "SUM(s.weight_kg*s.reps) AS volume FROM sets s JOIN activities a ON a.id=s.activity_id "
        f"WHERE {activities.VISIBLE} AND s.kind!='warmup' AND s.weight_kg>0 AND s.exercise=? "
        "GROUP BY a.day ORDER BY a.day", (uid, exercise))]
