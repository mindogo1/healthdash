"""The export of Samsung Health ("Download personal data"), for what is older than Health Connect gives out.

Samsung does not document the files. What is known: one CSV per kind of data, named
com.samsung.health.weight.20260101120000.csv, whose first line names the table and whose second line names the columns.
Some columns carry the table's name in front. Times are UTC, with the offset in a column of its own. Details, such as
the heart rate per minute, are in jsons/, and a column holds the file's name.

Rows count as Samsung Health like those from Health Connect, but carry a mark: MARK in ext_id, and as origin of samples.
"""
import csv
import io
import json
import logging
import os
import re
import threading
import time
import zipfile
from datetime import datetime, timezone

from . import activities, clock, db, ingest
from .ingest import IMPORTED, MARK

log = logging.getLogger("healthdash.samsung")

LIMIT = 2 * 1024 ** 3
BUCKET = 15 * 60  # heart rate, as the phone app sends it
STAGES = {"40001": "awake", "40002": "light", "40003": "deep", "40004": "rem"}
MEALS = {"100001": "breakfast", "100002": "lunch", "100003": "dinner"}
TABLE = re.compile(r"com\.samsung\.s?health\.(?:tracker\.)?([a-z_0-9.]+?)\.\d+\.csv")

# Codes of Samsung's HealthConstants.Exercise: (our type, name)
EXERCISES = {
    1001: ("walk", "Walk"), 1002: ("run", "Run"), 2001: ("sport", "Baseball"), 2002: ("sport", "Softball"),
    2003: ("sport", "Cricket"), 3001: ("sport", "Golf"), 3002: ("sport", "Billiards"), 3003: ("sport", "Bowling"),
    4001: ("sport", "Hockey"), 4002: ("sport", "Rugby"), 4003: ("sport", "Basketball"), 4004: ("sport", "Football"),
    4005: ("sport", "Handball"), 4006: ("sport", "American football"), 5001: ("sport", "Volleyball"),
    5002: ("sport", "Beach volleyball"), 6001: ("sport", "Squash"), 6002: ("sport", "Tennis"),
    6003: ("sport", "Badminton"), 6004: ("sport", "Table tennis"), 6005: ("sport", "Racquetball"),
    7001: ("yoga", "Tai chi"), 7002: ("sport", "Boxing"), 7003: ("sport", "Martial arts"), 8001: ("other", "Ballet"),
    8002: ("other", "Dancing"), 8003: ("other", "Ballroom dancing"), 9001: ("yoga", "Pilates"), 9002: ("yoga", "Yoga"),
    10001: ("yoga", "Stretching"), 10002: ("hiit", "Skipping rope"), 10003: ("other", "Hula hoop"),
    10007: ("hiit", "Circuit training"), 10008: ("hiit", "Mountain climbers"), 10009: ("hiit", "Jumping jacks"),
    10010: ("hiit", "Burpees"), 11001: ("sport", "Inline skating"), 11002: ("sport", "Hang gliding"),
    11004: ("sport", "Archery"), 11005: ("sport", "Horse riding"), 11007: ("ride", "Bike ride"),
    11008: ("sport", "Frisbee"), 11009: ("sport", "Roller skating"), 12001: ("hiit", "Aerobics"),
    13001: ("hike", "Hike"), 13002: ("sport", "Climbing"), 13003: ("hike", "Backpacking"),
    13004: ("ride", "Mountain biking"), 13005: ("sport", "Orienteering"), 14001: ("swim", "Swim"),
    14002: ("other", "Aqua fitness"), 14003: ("row", "Canoeing"), 14004: ("sport", "Sailing"),
    14005: ("sport", "Scuba diving"), 14006: ("sport", "Snorkelling"), 14007: ("row", "Kayaking"),
    14008: ("sport", "Kitesurfing"), 14009: ("row", "Rafting"), 14010: ("row", "Rowing"), 14011: ("sport", "Windsurfing"),
    14012: ("sport", "Sailing"), 14013: ("sport", "Water skiing"), 15001: ("cardio", "Stair machine"),
    15002: ("strength", "Weight machines"), 15003: ("ride", "Stationary bike"), 15004: ("row", "Rowing machine"),
    15005: ("run", "Treadmill run"), 15006: ("cardio", "Elliptical"), 16001: ("sport", "Cross-country skiing"),
    16002: ("sport", "Skiing"), 16003: ("sport", "Ice dancing"), 16004: ("sport", "Ice skating"),
    16006: ("sport", "Ice hockey"), 16007: ("sport", "Snowboarding"), 16008: ("sport", "Alpine skiing"),
    16009: ("hike", "Snowshoeing"),
    # 10004 to 10027: push-ups, squats, bench press and so on
    **{c: ("strength", "Strength training") for c in (10004, 10005, 10006, *range(10011, 10028))},
}


# ---- reading ----

class Odd(ValueError):
    """A row without what it needs. It is counted and left out."""


def number(text, least=None):
    """A positive number (or one of at least `least`), else None."""
    try:
        value = float(text)
    except (TypeError, ValueError):
        return None
    return value if (value > 0 if least is None else value >= least) and value < 1e9 else None


def need(value):
    if value is None:
        raise Odd("missing value")
    return value


def instant(text):
    """Epoch seconds. Written as UTC without saying so, or as milliseconds."""
    text = str(text or "").strip()
    if not text:
        raise Odd("missing time")
    if re.fullmatch(r"\d{11,}", text):
        ts = int(text) / 1000
    else:
        dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
        ts = (dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)).timestamp()
    if not 946684800 < ts < time.time() + 86400:  # 2000 until now
        raise Odd("impossible time")
    return ts


def local_day(ts, offset):
    """The calendar day where the person was, from "UTC+0200" or milliseconds; without either, our own zone."""
    offset = (offset or "").strip()
    if found := re.fullmatch(r"(?:UTC|GMT)([+-])(\d\d):?(\d\d)", offset):
        away = (int(found[2]) * 60 + int(found[3])) * (-60 if found[1] == "-" else 60)
    elif re.fullmatch(r"-?\d+", offset) and abs(int(offset)) <= 14 * 3600e3:
        away = int(offset) / 1000
    else:
        return clock.day_of(ts)
    return datetime.fromtimestamp(ts + away, timezone.utc).date().isoformat()


def calendar_day(text):
    """day_time is the midnight of a calendar day, written as if that day were in UTC."""
    return datetime.fromtimestamp(instant(text), timezone.utc).date().isoformat()


def midnight(day):
    return datetime.fromisoformat(day).replace(tzinfo=clock.TZ).timestamp()


class Export:
    def __init__(self, archive):
        self.zip, self.tables, self.files = archive, {}, {}
        self.skipped, self.useless = 0, []
        for info in archive.infolist():
            name = re.split(r"[\\/]", info.filename)[-1]
            if found := TABLE.fullmatch(name):
                self.tables.setdefault(found[1], []).append(info)
            elif name.endswith(".json"):
                self.files[name] = info

    def rows(self, table):
        for info in self.tables.get(table, []):
            with self.zip.open(info) as raw:
                lines = csv.reader(io.TextIOWrapper(raw, encoding="utf-8-sig", errors="replace", newline=""))
                head = next(lines, [])
                if head and TABLE.fullmatch(f"{head[0].strip()}.1.csv"):  # "com.samsung.health.weight,7006003,6"
                    head = next(lines, [])
                # The same name can occur with and without the table in front; the one with it is the measurement.
                names = [(c.strip().rsplit(".", 1)[-1], c.strip().startswith("com.samsung.")) for c in head]
                order = sorted(range(len(names)), key=lambda i: names[i][1])
                for line in lines:
                    row = {}
                    for i in order:
                        if i < len(line) and (line[i] or names[i][0] not in row):
                            row[names[i][0]] = line[i].strip()
                    if any(row.values()):
                        yield row

    def each(self, table, read):
        """Calls read for every row and counts those that make no sense."""
        rows, bad, row = 0, 0, {}
        for row in self.rows(table):
            rows += 1
            try:
                read(row)
            except (ValueError, KeyError, TypeError, AttributeError, OverflowError) as err:
                bad += 1
                if bad <= 2:
                    log.warning("Skipped a row of %s: %s", table, err if isinstance(err, Odd) else type(err).__name__)
        self.skipped += bad
        if rows and bad == rows:
            self.useless.append(table)
            log.warning("Understood nothing in %s, with the columns %s", table, ", ".join(row))

    def details(self, name):
        info = self.files.get(name or "")
        if not info or info.file_size > 32 * 1024 ** 2:
            return []
        try:
            found = json.loads(self.zip.read(info))
        except ValueError:
            return []
        return [p for p in found if isinstance(p, dict)] if isinstance(found, list) else []


class Found:
    """Everything to store, collected first so that the database is locked only briefly."""

    def __init__(self, export):
        self.x = export
        self.samples, self.sleep, self.water, self.food, self.workouts = {}, {}, {}, {}, {}
        for read in (self._steps, self._energy, self._floors, self._heart, self._hrv, self._readings, self._body,
                     self._sleep, self._exercise, self._water, self._food):
            read()

    def sample(self, metric, ts, day, value, lo=None, hi=None, key=None):
        self.samples[metric, f"{MARK}:{key or f'{ts:.3f}'}"] = (ts, day, value, lo, hi)

    def _daily(self, metric, totals):
        for day, value in totals.items():
            if value:
                self.sample(metric, midnight(day), day, value, key=day)

    def _steps(self):
        """Each device has a row per day, and one row (source -2) is Samsung's sum without double counting."""
        merged, single = {}, {}

        def read(r):
            day = calendar_day(r["day_time"])
            values = (number(r.get("count") or r.get("step_count")) or 0, number(r.get("distance")) or 0)
            into = merged if r.get("source_type") == "-2" else single
            into[day] = tuple(map(max, values, into.get(day, (0, 0))))
        self.x.each("step_daily_trend", read)
        self.x.each("pedometer_day_summary", read)
        for i, metric in enumerate(("steps", "distance")):
            self._daily(metric, {d: v[i] for d, v in {**single, **merged}.items()})

    def _energy(self):
        active, total = {}, {}

        def read(r):
            day, used, rest = calendar_day(r["day_time"]), number(r.get("active_calorie"), 0), number(r.get("rest_calorie"))
            active[day] = max(active.get(day, 0), need(used))
            if rest:
                total[day] = max(total.get(day, 0), used + rest)
        self.x.each("calories_burned.details", read)
        self._daily("active_kcal", active)
        self._daily("total_kcal", total)

    def _floors(self):
        devices = {}

        def read(r):
            day = local_day(instant(r["start_time"]), r.get("time_offset"))
            of = devices.setdefault(day, {})
            of[r.get("deviceuuid")] = of.get(r.get("deviceuuid"), 0) + need(number(r["floor"], 0))
        self.x.each("floors_climbed", read)
        self._daily("floors", {day: max(of.values()) for day, of in devices.items()})

    def _heart(self):
        buckets = {}

        def add(ts, offset, bpm, lo, hi):
            b = buckets.setdefault(int(ts // BUCKET) * BUCKET, [0, 0, bpm, bpm, offset])
            b[0] += bpm
            b[1] += 1
            b[2], b[3] = min(b[2], lo or bpm), max(b[3], hi or bpm)

        def read(r):
            points = self.x.details(r.get("binning_data"))
            for p in points:
                if number(p.get("heart_rate")) and p.get("start_time"):
                    add(instant(p["start_time"]), r.get("time_offset"), float(p["heart_rate"]),
                        number(p.get("heart_rate_min")), number(p.get("heart_rate_max")))
            if not points:
                add(instant(r["start_time"]), r.get("time_offset"), need(number(r["heart_rate"])),
                    number(r.get("min")), number(r.get("max")))
        self.x.each("heart_rate", read)
        for ts, (total, count, lo, hi, offset) in buckets.items():
            self.sample("heart_rate", ts, local_day(ts, offset), total / count, lo, hi)

    def _hrv(self):
        def read(r):
            values = [v for p in self.x.details(r.get("binning_data")) if (v := number(p.get("rmssd")))]
            if values:
                ts = instant(r["start_time"])
                self.sample("hrv", ts, local_day(ts, r.get("time_offset")), sum(values) / len(values))
        self.x.each("hrv", read)

    def _readings(self):
        def reader(metric, value):
            def read(r):
                got = value(r)
                if got is not None:
                    ts = instant(r["start_time"])
                    self.sample(metric, ts, local_day(ts, r.get("time_offset")), got)
            return read
        self.x.each("oxygen_saturation", reader("spo2", lambda r: need(number(r.get("spo2") or r.get("oxygen_saturation")))))
        self.x.each("respiratory_rate", reader(
            "respiratory_rate", lambda r: None if r.get("is_outlier") == "1" else number(r["average"])))
        # Only the difference from the usual temperature says anything, and it takes some nights to know that.
        self.x.each("skin_temperature", reader("skin_temp_delta", lambda r: (
            float(r["temperature"]) - float(r["baseline"]) if number(r["temperature"]) and number(r.get("baseline")) else None)))

    def _body(self):
        def read(r):
            ts = instant(r["start_time"])
            day = local_day(ts, r.get("time_offset"))
            self.sample("weight", ts, day, need(number(r["weight"])))
            for metric, column in (("body_fat", "body_fat"), ("lean_mass", "fat_free_mass")):
                if value := number(r.get(column)):
                    self.sample(metric, ts, day, value)
        self.x.each("weight", read)

    def _sleep(self):
        parts = {}

        def stage(r):
            part = STAGES.get(r["stage"])
            if part:
                of = parts.setdefault(r["sleep_id"], dict.fromkeys(("deep", "rem", "light", "awake"), 0))
                of[part] += max(0, instant(r["end_time"]) - instant(r["start_time"]))

        def night(r):
            start, end = instant(r["start_time"]), instant(r["end_time"])
            if not 0 < end - start < 86400:
                raise Odd("impossible length")
            self.sleep[r.get("datauuid") or f"{start:.0f}"] = (
                local_day(end, r.get("time_offset")), start, end,
                *(parts.get(r.get("datauuid")) or dict.fromkeys(("deep", "rem", "light", "awake"))).values())
        self.x.each("sleep_stage", stage)
        self.x.each("sleep", night)

    def _exercise(self):
        def read(r):
            start = instant(r["start_time"])
            length = number(r.get("duration"))
            length = length / 1000 if length else instant(r["end_time"]) - start
            if not 0 < length < 2 * 86400:
                raise Odd("impossible length")
            kind, name = EXERCISES.get(int(number(r.get("exercise_type")) or 0), ("other", "Workout"))
            day, count = local_day(start, r.get("time_offset")), number(r.get("count"))
            self.workouts[r.get("datauuid") or f"{start:.0f}"] = dict(
                type=kind, title=name, start_ts=start, day=day, duration_s=length, distance_m=number(r.get("distance")),
                calories=number(r.get("calorie")), avg_hr=number(r.get("mean_heart_rate")),
                max_hr=number(r.get("max_heart_rate")),
                steps=round(count) if count and r.get("count_type") == "30001" else None)
            if fitness := number(r.get("vo2_max")):
                self.sample("vo2_max", start, day, fitness)
        self.x.each("exercise", read)

    def _water(self):
        def read(r):
            ts = instant(r["start_time"])
            if ml := number(r["amount"], 0):  # zero: taken back
                self.water[r.get("datauuid") or f"{ts:.0f}"] = (local_day(ts, r.get("time_offset")), ts, ml)
        self.x.each("water_intake", read)

    def _food(self):
        about = {}
        self.x.each("food_info", lambda r: about.update({r["datauuid"]: r}))

        def read(r, macros):
            ts, kcal = instant(r["start_time"]), need(number(r["calorie"], 0))
            meal = MEALS.get(r.get("meal_type"), "snack")
            name = r.get("name") or r.get("title") or about.get(r.get("food_info_id"), {}).get("name") or meal.capitalize()
            return (local_day(ts, r.get("time_offset")), ts, meal, name[:200], kcal, *macros(r, kcal))

        def scaled(r, kcal):
            """The food is described per serving, so its energy tells how much of it was eaten."""
            info = about.get(r.get("food_info_id"), {})
            whole = number(info.get("calorie"))
            return [None if not whole or (v := number(info.get(c), 0)) is None else v * kcal / whole
                    for c in ("protein", "carbohydrate", "total_fat")]
        self.x.each("food_intake", lambda r: self.food.update({r.get("datauuid") or r["start_time"]: read(r, scaled)}))
        # Whole meals from other apps. Days with single foods already include them.
        known = {f[0] for f in self.food.values()}

        def meal(r):
            row = read(r, lambda r, _: [number(r.get(c), 0) for c in ("protein", "carbohydrate", "total_fat")])
            if row[0] not in known:
                self.food[r.get("datauuid") or r["start_time"]] = row
        self.x.each("nutrition", meal)


# ---- storing ----

def store(uid, found):
    with db.tx() as con:
        con.executemany(ingest.UPSERT, [(uid, metric, key, "", MARK, *rest)
                                        for (metric, key), rest in found.samples.items()])
        for table, columns, rows in (
                ("sleep", "day,start_ts,end_ts,deep_s,rem_s,light_s,awake_s", found.sleep),
                ("water", "day,ts,ml", found.water),
                ("food", "day,ts,meal,name,kcal,protein,carbs,fat", found.food)):
            names = columns.split(",")
            con.executemany(
                f"INSERT INTO {table} (user_id,source,ext_id,{columns}) VALUES (?,'hc',?{',?' * len(names)}) "
                f"ON CONFLICT(user_id,ext_id) DO UPDATE SET {','.join(f'{c}=excluded.{c}' for c in names)}",
                [(uid, f"{MARK}:{key}", *row) for key, row in rows.items()])
        for key, fields in found.workouts.items():
            activities.upsert(con, uid, "hc", f"{MARK}:{key}", **fields)
        ingest.drop_copies(con, uid)
        if found.workouts:
            days = [w["day"] for w in found.workouts.values()]
            activities.mark_duplicates(con, uid, min(days), max(days))


def remove(uid):
    with db.tx() as con:
        con.execute("DELETE FROM samples WHERE user_id=? AND origin=?", (uid, MARK))
        span = con.execute(f"SELECT MIN(day),MAX(day) FROM activities WHERE user_id=? AND {IMPORTED}", (uid,)).fetchone()
        for table in ("sleep", "water", "food", "activities"):
            con.execute(f"DELETE FROM {table} WHERE user_id=? AND {IMPORTED}", (uid,))
        if span[0]:
            activities.mark_duplicates(con, uid, *span)
        db.set_setting(con, uid, "samsung_import", None)


# ---- one import at a time per person ----

_busy, _lock = set(), threading.Lock()


def path(uid):
    return os.path.join(os.path.dirname(os.path.abspath(db.DB_PATH)), f"import-{int(uid)}.zip")


def discard(uid):
    try:
        os.remove(path(uid))
    except FileNotFoundError:
        pass


def clean_up():
    """Uploads that were never finished would only fill the backups."""
    folder = os.path.dirname(path(0))
    for name in os.listdir(folder) if os.path.isdir(folder) else ():
        if re.fullmatch(r"import-\d+\.zip", name):
            os.remove(os.path.join(folder, name))


def status(con, uid):
    return {"state": "running"} if uid in _busy else db.get_setting(con, uid, "samsung_import")


def busy(uid):
    return uid in _busy


def start(uid):
    with _lock:
        if uid in _busy:
            return
        _busy.add(uid)
    threading.Thread(target=run, args=(uid,), daemon=True).start()


def run(uid):
    try:
        result = {"state": "done", **load(uid, path(uid))}
    except (zipfile.BadZipFile, EOFError):
        result = {"state": "failed", "error": "That is not a complete ZIP file. Please choose the export of Samsung Health."}
    except Odd as err:
        result = {"state": "failed", "error": str(err)}
    except Exception as err:
        log.exception("The import failed")
        result = {"state": "failed", "error": f"The import failed ({type(err).__name__}). HealthDash's log says more."}
    try:
        discard(uid)
        with db.tx() as con:
            db.set_setting(con, uid, "samsung_import", {**result, "at": time.time()})
    finally:
        _busy.discard(uid)


def load(uid, file):
    csv.field_size_limit(16 * 1024 ** 2)
    with zipfile.ZipFile(file) as archive:
        export = Export(archive)
        if not export.tables:
            raise Odd("There is no Samsung Health data in that. It should contain files such as "
                      "com.samsung.shealth.sleep.2026….csv.")
        found = Found(export)
    store(uid, found)
    days = [r[1] for r in found.samples.values()] + [w["day"] for w in found.workouts.values()] + [
        r[0] for rows in (found.sleep, found.water, found.food) for r in rows.values()]
    per = {}
    for metric, _ in found.samples:
        per[metric] = per.get(metric, 0) + 1
    counts = {"days of steps": per.get("steps", 0), "nights": len(found.sleep), "workouts": len(found.workouts),
              "days with heart rate": len({r[1] for (m, _), r in found.samples.items() if m == "heart_rate"}),
              "weigh-ins": per.get("weight", 0), "drinks": len(found.water), "foods": len(found.food)}
    log.info("Imported a Samsung Health export: %s", {**per, **counts})
    return {"counts": counts, "first": min(days, default=None), "last": max(days, default=None),
            "skipped": export.skipped, "useless": sorted(export.useless)}
