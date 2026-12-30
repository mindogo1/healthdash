"""The trend wall: each metric against the period before it, and the detail behind one metric.

Rules that keep the numbers honest:
- Running totals such as steps leave out today, because the day is not over.
- A period is compared with the one before only if both hold enough data.
- Days before the first data do not count as days without exercise.
"""
from statistics import mean, median, variance

from . import clock, db, nutrition, ratings, stats

# section: which half of the wall. total: grows during the day. weekly: exercise, summed per week, where a day
# without data is a real zero. better: which direction is good, None if that depends on the person.
METRICS = {
    "sleep_h": dict(name="Sleep", section="health", better="up", goal="sleep_h", module="sleep"),
    "resting_hr": dict(name="Resting heart rate", section="health", better="down"),
    "hrv": dict(name="Heart rate variability", section="health", better="up"),
    "spo2": dict(name="Blood oxygen", section="health", better="up"),
    "respiratory_rate": dict(name="Breathing rate", section="health", better=None),
    "weight": dict(name="Weight", section="health", better=None, goal="weight", module="body"),
    "body_fat": dict(name="Body fat", section="health", better=None, module="body"),
    "water_ml": dict(name="Water", section="health", better="up", goal="water_ml", total=True, module="water"),
    "kcal": dict(name="Calories eaten", section="health", better=None, goal="kcal", at_most=True, total=True,
                 module="food"),
    "protein": dict(name="Protein", section="health", better="up", goal="protein", total=True, module="food"),
    "steps": dict(name="Steps", section="exercise", better="up", goal="steps", total=True),
    "distance_km": dict(name="Distance on foot", section="exercise", better="up", total=True),
    "active_kcal": dict(name="Active calories", section="exercise", better="up", total=True),
    "active_min": dict(name="Workout time", section="exercise", better="up", weekly=True),
    "workouts": dict(name="Workouts", section="exercise", better="up", weekly=True),
    "run_km": dict(name="Running", section="exercise", better="up", weekly=True),
    "run_pace": dict(name="Running pace", section="exercise", better="down"),
    "swim_m": dict(name="Swimming", section="exercise", better="up", weekly=True),
    "swim_pace": dict(name="Swimming pace", section="exercise", better="down"),
    "ride_km": dict(name="Cycling", section="exercise", better="up", weekly=True),
    "volume_kg": dict(name="Weight lifted", section="exercise", better="up", weekly=True),
    "vo2_max": dict(name="VO₂ max", section="exercise", better="up"),
}


def _values(days, key):
    """(day, value) for days that count towards an average."""
    m, today = METRICS[key], clock.today()
    return [(d["day"], d[key]) for d in days
            if d.get(key) is not None and not (m.get("total") and d["day"] == today)]


def _first_day(con, uid):
    row = con.execute(
        "SELECT MIN(day) FROM (SELECT MIN(day) AS day FROM activities WHERE user_id=:u AND hidden=0 "
        "UNION ALL SELECT MIN(day) FROM sleep WHERE user_id=:u UNION ALL SELECT MIN(day) FROM water WHERE user_id=:u "
        "UNION ALL SELECT MIN(day) FROM food WHERE user_id=:u " +
        # one MIN per type lets SQLite use the index instead of reading every heart rate sample
        "".join(f"UNION ALL SELECT MIN(day) FROM samples WHERE user_id=:u AND type='{t}' "
                for t in (*stats.TOTALS, *stats.AVERAGES, *stats.LATEST)) + ")", {"u": uid}).fetchone()[0]
    return row or clock.today()


def _periods(con, uid, n):
    """Load the period and the one before it, cut at the first day with any data."""
    today, first = clock.today(), min(_first_day(con, uid), clock.today())
    if n is None:
        start = first
    else:
        start = max(clock.shift(today, 1 - n), first)
    before = clock.shift(today, 1 - 2 * n) if n else None
    load = max(before, first) if before else start
    rows = list(stats.daily(con, uid, min(load, start), today, all_day_hr=False).values())
    current = [d for d in rows if d["day"] >= start]
    # Half a period is no fair comparison, so the earlier one has to be covered completely.
    previous = [d for d in rows if d["day"] < start] if before and before >= first else []
    return start, current, previous


def _average(days, key):
    vals = [v for _, v in _values(days, key)]
    if not vals:
        return None
    return sum(vals) / len(days) * 7 if METRICS[key].get("weekly") else mean(vals)


def _goals(con, uid):
    return {**db.get_setting(con, uid, "goals"), "gaining": nutrition.gaining(con, uid)}


def _goal_met(at_most, goal, value):
    return 0 < value <= goal if at_most else value >= goal


def summary(key, current, previous, goals):
    m, vals = METRICS[key], _values(current, key)
    if not vals or (m.get("weekly") and not any(v for _, v in vals)):
        return None
    last = [v for v in vals if v[1]][-1] if m.get("weekly") else vals[-1]  # the last run, not the last rest day
    out = {"key": key, "name": m["name"], "section": m["section"], "weekly": bool(m.get("weekly")),
           "average": _average(current, key), "count": len(vals), "latest": last[1], "latest_day": last[0]}
    before = _values(previous, key)
    enough = previous if m.get("weekly") else len(before) >= 3 and len(before) >= len(vals) / 2 and len(vals) >= 3
    if enough:
        prev = _average(previous, key)
        change = out["average"] - prev
        better = m["better"]
        if key == "weight" and goals.get("weight"):
            better = "down" if prev > goals["weight"] else "up"
        out.update(previous=prev, change=change,
                   percent=change / prev if prev else None,
                   good=None if not better else (change > 0) == (better == "up"))
    goal = goals.get(m["goal"]) if m.get("goal") else None
    if goal:
        # Calories are a ceiling, unless the plan is to gain weight.
        at_most = bool(m.get("at_most")) and not goals.get("gaining")
        out["goal"], out["at_most"] = goal, at_most
        if key != "weight":  # a target to reach, not something to hit daily
            out["goal_days"] = sum(_goal_met(at_most, goal, v) for _, v in vals)
    return out


def _spark(days, key):
    """About a dozen points that show the direction."""
    size = max(1, -(-len(days) // 14))
    if METRICS[key].get("weekly") and len(days) >= 28:
        size = -(-size // 7) * 7  # whole weeks, or a fixed training day looks like ups and downs
    groups = [days[max(0, i - size):i] for i in range(len(days), 0, -size)][::-1]
    if len(groups) > 2 and len(groups[0]) < size:
        groups = groups[1:]
    out = []
    for grp in groups:
        vals = [v for _, v in _values(grp, key)]
        out.append(mean(vals) if vals else None)
    return out


def wall(con, uid, n):
    goals, modules = _goals(con, uid), db.get_setting(con, uid, "modules")
    start, current, previous = _periods(con, uid, n)
    cards, who = [], ratings.person(con, uid)
    for key, m in METRICS.items():
        if m.get("module") and not modules.get(m["module"]):
            continue
        card = summary(key, current, previous, goals)
        if card:
            r = ratings.average(card, current, who) or {}
            cards.append({**card, "spark": _spark(current, key), "level": r.get("level"), "missing": r.get("missing", False)})
    return {"start": start, "end": clock.today(), "days": len(current), "compared": bool(previous), "cards": cards,
            "patterns": patterns(current, modules)}


# ---- what goes together ----

# (key, days split into two groups by, measured metric, day offset of the measurement, lower case description)
def _pairs():
    trained = lambda d: d["workouts"] > 0
    return [
        ("workout_sleep", trained, "sleep_h", 1),
        ("workout_resting_hr", trained, "resting_hr", 1),
        ("workout_hrv", trained, "hrv", 1),
        ("sleep_steps", "sleep_h", "steps", 0),
        ("sleep_kcal", "sleep_h", "kcal", 0),
        ("sleep_hrv", "sleep_h", "hrv", 0),
        ("sleep_resting_hr", "sleep_h", "resting_hr", 0),
        ("steps_sleep", "steps", "sleep_h", 1),
    ]


def patterns(days, modules):
    """Compare days in pairs of groups and report only clear differences.

    Several comparisons run at once and neighbouring days resemble each other, so the bar is high: at least
    10 days in each group and a Welch t of 3 or more. Even then it is a link, not a cause."""
    by_day, today = {d["day"]: d for d in days}, clock.today()
    found, tested = [], 0
    for name, split, metric, offset in _pairs():
        if any(METRICS[k].get("module") and not modules.get(METRICS[k]["module"])
               for k in (metric, split) if k in METRICS):
            continue
        limit = None
        if isinstance(split, str):
            known = [v for _, v in _values(days, split)]
            if len(known) < 20:
                continue
            limit = median(known)
        yes, no = [], []
        for d in days:
            other = by_day.get(clock.shift(d["day"], offset))
            if not other or other.get(metric) is None or (METRICS[metric].get("total") and other["day"] == today):
                continue
            if name == "sleep_resting_hr" and other.get("resting_hr_estimated"):
                continue  # a longer night has more half hours to pick the lowest from
            if limit is None:
                (yes if split(d) else no).append(other[metric])
            elif d.get(split) is not None and not (METRICS[split].get("total") and d["day"] == today):
                (yes if d[split] > limit else no).append(other[metric])
        if min(len(yes), len(no)) < 10:
            continue
        tested += 1
        spread = (variance(yes) / len(yes) + variance(no) / len(no)) ** .5
        diff = mean(yes) - mean(no)
        if spread == 0 or abs(diff) / spread < 3:
            continue
        found.append({"key": name, "metric": metric, "limit": limit, "with": mean(yes), "without": mean(no),
                      "n_with": len(yes), "n_without": len(no), "strength": abs(diff) / spread})
    found.sort(key=lambda p: -p["strength"])
    return {"tested": tested, "found": found}


# ---- one metric ----

def _rolling(rows, key, size=7):
    """Trailing average; needs values on at least 3 of the days."""
    out = {}
    for i, d in enumerate(rows):
        vals = [v for _, v in _values(rows[max(0, i - size + 1):i + 1], key)]
        if len(vals) >= 3:
            out[d["day"]] = mean(vals)
    return out


def _pace(vals):
    """Change per week from a straight line through the values."""
    if len(vals) < 5:
        return None
    base = vals[0][0]
    xs = [len(clock.days(base, d)) - 1 for d, _ in vals]
    if xs[-1] < 14:
        return None
    mx, my = mean(xs), mean(v for _, v in vals)
    return 7 * sum((x - mx) * (v - my) for x, (_, v) in zip(xs, vals)) / sum((x - mx) ** 2 for x in xs)


def _bedtimes(con, uid, d0, d1):
    """Hours from midnight of the longest sleep per day: going to bed at 23:00 is -1."""
    out = {}
    for day, nights in stats._nights(con.execute(
            "SELECT * FROM sleep WHERE user_id=? AND day BETWEEN ? AND ?", (uid, d0, d1)).fetchall()).items():
        night = max(nights, key=lambda r: r["end_ts"] - r["start_ts"])
        midnight = clock.parse(day + "T00:00:00").timestamp()
        out[day] = ((night["start_ts"] - midnight) / 3600, (night["end_ts"] - midnight) / 3600)
    return out


def detail(con, uid, key, n):
    goals = _goals(con, uid)
    start, current, previous = _periods(con, uid, n)
    m, vals = METRICS[key], _values(current, key)
    top = summary(key, current, previous, goals)
    out = {"key": key, "name": m["name"], "section": m["section"], "weekly": bool(m.get("weekly")), "better": m["better"],
           "start": start, "end": clock.today(), "days": len(current), "summary": top}
    if not top:
        return out
    out["rating"] = ratings.average(top, current, ratings.person(con, uid))
    shown = [v for v in vals if v[1]] if m.get("weekly") else vals
    high, low = max(shown, key=lambda v: v[1]), min(shown, key=lambda v: v[1])
    out["highest"], out["lowest"] = {"day": high[0], "value": high[1]}, {"day": low[0], "value": low[1]}
    if key == "resting_hr":
        out["estimated"] = sum(bool(d.get("resting_hr_estimated")) for d in current)
    if key in ("weight", "body_fat"):
        out["pace"] = _pace(vals)

    rolling = _rolling(previous[-6:] + current, key)
    parts = ("deep_h", "rem_h", "light_h") if key == "sleep_h" else ()
    beds = _bedtimes(con, uid, start, clock.today()) if key == "sleep_h" else {}
    out["points"] = [{"day": d["day"], "value": d.get(key), "average": rolling.get(d["day"]),
                      **{p: d.get(p) for p in parts},
                      **({"bed": beds[d["day"]][0], "wake": beds[d["day"]][1]} if d["day"] in beds else {})}
                     for d in current]
    if len(beds) >= 5:
        for name, i in (("bed", 0), ("wake", 1)):
            middle = median(b[i] for b in beds.values())
            out[name] = {"median": middle, "varies": mean(abs(b[i] - middle) for b in beds.values())}

    if len(current) >= 21:
        groups = [[] for _ in range(7)]
        for day, v in vals:
            groups[clock.weekday(day)].append(v)
        out["weekdays"] = [mean(grp) if grp else None for grp in groups]

    # Months always look back a year, whatever period is chosen.
    first, today = _first_day(con, uid), clock.today()
    year = max(first, clock.shift(today, -365)[:8] + "01")
    months = {}
    for d in stats.daily(con, uid, min(year, today), today, all_day_hr=False).values():
        months.setdefault(d["day"][:7], []).append(d)
    out["months"] = [{"day": month + "-01", "value": _average(days, key), "count": len(_values(days, key))}
                     for month, days in months.items()]
    return out
