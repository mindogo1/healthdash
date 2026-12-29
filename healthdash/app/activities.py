"""Workouts from every source, and the rule for one session recorded twice."""
from . import clock


TYPES = {
    "strength": "Strength", "run": "Run", "swim": "Swim", "walk": "Walk", "hike": "Hike",
    "ride": "Ride", "row": "Row", "hiit": "HIIT", "yoga": "Yoga & mobility",
    "cardio": "Cardio machine", "sport": "Sport", "other": "Other",
}

# Health Connect ExerciseSessionRecord.EXERCISE_TYPE_* codes: (our type, name)
HC_TYPES = {
    2: ("sport", "Badminton"), 4: ("sport", "Baseball"), 5: ("sport", "Basketball"),
    8: ("ride", "Bike ride"), 9: ("ride", "Stationary bike"), 10: ("hiit", "Boot camp"),
    11: ("sport", "Boxing"), 13: ("strength", "Calisthenics"), 14: ("sport", "Cricket"),
    16: ("other", "Dancing"), 25: ("cardio", "Elliptical"), 26: ("other", "Exercise class"),
    27: ("sport", "Fencing"), 28: ("sport", "American football"),
    29: ("sport", "Australian football"), 31: ("sport", "Frisbee"), 32: ("sport", "Golf"),
    33: ("yoga", "Guided breathing"), 34: ("sport", "Gymnastics"), 35: ("sport", "Handball"),
    36: ("hiit", "HIIT"), 37: ("hike", "Hike"), 38: ("sport", "Ice hockey"),
    39: ("sport", "Ice skating"), 44: ("sport", "Martial arts"), 46: ("row", "Paddling"),
    47: ("sport", "Paragliding"), 48: ("yoga", "Pilates"), 50: ("sport", "Racquetball"),
    51: ("sport", "Climbing"), 52: ("sport", "Roller hockey"), 53: ("row", "Rowing"),
    54: ("row", "Rowing machine"), 55: ("sport", "Rugby"), 56: ("run", "Run"),
    57: ("run", "Treadmill run"), 58: ("sport", "Sailing"), 59: ("sport", "Scuba diving"),
    60: ("sport", "Skating"), 61: ("sport", "Skiing"), 62: ("sport", "Snowboarding"),
    63: ("hike", "Snowshoeing"), 64: ("sport", "Football"), 65: ("sport", "Softball"),
    66: ("sport", "Squash"), 68: ("cardio", "Stair climbing"), 69: ("cardio", "Stair machine"),
    70: ("strength", "Strength training"), 71: ("yoga", "Stretching"), 72: ("sport", "Surfing"),
    73: ("swim", "Open water swim"), 74: ("swim", "Pool swim"), 75: ("sport", "Table tennis"),
    76: ("sport", "Tennis"), 78: ("sport", "Volleyball"), 79: ("walk", "Walk"),
    80: ("sport", "Water polo"), 81: ("strength", "Weightlifting"), 82: ("other", "Wheelchair"),
    83: ("yoga", "Yoga"),
}

PRIORITY = {"hevy": 0, "manual": 1, "hc": 2}
GYM = {"strength", "hiit", "cardio", "other"}


def upsert(con, uid, source, ext_id, **f):
    cols = ["type", "title", "start_ts", "day", "duration_s", "distance_m", "calories",
            "steps", "avg_hr", "max_hr", "notes"]
    f.setdefault("notes", "")
    con.execute(
        f"INSERT INTO activities (user_id,source,ext_id,{','.join(cols)}) "
        f"VALUES (?,?,?,{','.join('?' * len(cols))}) ON CONFLICT(user_id,source,ext_id) DO UPDATE SET "
        + ",".join(f"{c}=excluded.{c}" for c in cols),
        [uid, source, ext_id] + [f.get(c) for c in cols])
    return con.execute("SELECT id FROM activities WHERE user_id=? AND source=? AND ext_id=?",
                       (uid, source, ext_id)).fetchone()["id"]


def _same_session(a, b):
    end_a, end_b = a["start_ts"] + a["duration_s"], b["start_ts"] + b["duration_s"]
    overlap = min(end_a, end_b) - max(a["start_ts"], b["start_ts"])
    shorter = min(a["duration_s"], b["duration_s"])
    if shorter <= 0 or overlap < shorter * 0.5:
        return False
    if a["type"] == b["type"]:
        return True
    if a["source"] == b["source"] == "hc" and a["ext_id"].startswith("samsung:") != b["ext_id"].startswith("samsung:"):
        return True  # one watch, twice: from Samsung's export and through Health Connect, which name some types differently
    return "hevy" in (a["source"], b["source"]) and a["type"] in GYM and b["type"] in GYM


def mark_duplicates(con, uid, d0, d1):
    """The watch and Hevy often record the same gym session. Keep the richest record and point
    the others at it, so totals count it once and its heart rate still shows."""
    rows = con.execute(
        "SELECT * FROM activities WHERE user_id=? AND day BETWEEN date(?,'-1 day') AND date(?,'+1 day')",
        (uid, d0, d1)).fetchall()
    rows.sort(key=lambda r: (PRIORITY[r["source"]], -(r["distance_m"] or 0), -r["duration_s"], r["id"]))
    kept = {}
    for r in rows:
        near = [k for n in (-1, 0, 1) for k in kept.get(clock.shift(r["day"], n), ())]
        owner = next((k["id"] for k in near if _same_session(k, r)), None)
        if owner is None:
            kept.setdefault(r["day"], []).append(r)
        if owner != r["dup_of"]:
            con.execute("UPDATE activities SET dup_of=? WHERE id=?", (owner, r["id"]))


VISIBLE = "a.user_id=? AND a.dup_of IS NULL AND a.hidden=0"


def fetch(con, uid, where="", args=(), limit=None):
    """Visible activities, newest first, with gaps filled from their duplicates."""
    fill = ", ".join(
        f"COALESCE(a.{c}, (SELECT MAX(d.{c}) FROM activities d WHERE d.dup_of=a.id)) AS {c}"
        for c in ("distance_m", "calories", "steps", "avg_hr", "max_hr"))
    sql = (f"SELECT a.id,a.source,a.type,a.title,a.start_ts,a.day,a.duration_s,a.notes,{fill}, "
           "(SELECT COUNT(*) FROM sets s WHERE s.activity_id=a.id) AS n_sets, "
           "(SELECT SUM(s.weight_kg*s.reps) FROM sets s WHERE s.activity_id=a.id AND s.kind!='warmup') AS volume_kg, "
           "(SELECT GROUP_CONCAT(d.source) FROM activities d WHERE d.dup_of=a.id AND d.source!=a.source) AS also "
           f"FROM activities a WHERE {VISIBLE} {where} ORDER BY a.start_ts DESC")
    if limit:
        sql += f" LIMIT {int(limit)}"
    return [dict(r) for r in con.execute(sql, (uid, *args))]
