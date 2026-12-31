"""HTTP. Two apps: the dashboard, and a port for phones: health data in, and the companion app."""
import io
import json
import os
import re
import threading
import time
import uuid
from urllib.parse import quote, urlsplit

import segno
from flask import Flask, abort, g, jsonify, request, send_from_directory
from werkzeug.exceptions import HTTPException

from . import accounts, activities, clock, db, hass, hevy, ingest, nutrition, ratings, samsung, stats, trends

DEV = os.environ.get("HEALTHDASH_DEV") == "1"
INGRESS_PROXY = "172.30.32.2"
HOOK_PORT = 8098
MEALS = ("breakfast", "lunch", "dinner", "snack")
STATIC = os.path.join(os.path.dirname(__file__), "static")
VERSION = os.environ.get("BUILD_VERSION", "dev")


class Bad(Exception):
    """Invalid input; the message is shown to the user."""


# ---- input checks ----

def _bad(message):
    raise Bad(message)


def body():
    data = request.get_json()  # also insists on application/json, which blocks cross-site form posts
    if not isinstance(data, dict):
        raise Bad("Expected a JSON object.")
    return data


def num(data, key, label, lo=0, hi=1e6, required=True):
    value = data.get(key)
    if value is None or value == "":
        if required:
            raise Bad(f"{label} is missing.")
        return None
    try:
        value = float(value)
    except (TypeError, ValueError):
        raise Bad(f"{label} must be a number.") from None
    if not lo <= value <= hi:
        raise Bad(f"{label} must be between {lo:g} and {hi:g}.")
    return value


def entry_id():
    """The companion app names its entries, so that sending one twice stores it once."""
    own = request.headers.get("X-Entry-Id", "")
    return f"app:{own}" if re.fullmatch(r"[0-9a-f-]{20,40}", own) else uuid.uuid4().hex


def made_at():
    """When a change was made. The app says how long ago, so the phone's clock does not matter."""
    try:
        ago = float(request.headers.get("X-Made-Ago", 0))
    except ValueError:
        ago = 0
    return time.time() - (ago if 0 < ago < 1e9 else 0)


def text(data, key, label, limit=200, required=False):
    value = str(data.get(key) or "").strip()
    if required and not value:
        raise Bad(f"{label} is missing.")
    return value[:limit]


def a_day(value, default=None):
    try:
        return clock.shift(value, 0) if value else (default or clock.today())
    except (TypeError, ValueError, OverflowError):
        raise Bad("That date is not valid.") from None


def moment(data, key="at"):
    """A local date-time from the form, or now."""
    try:
        ts = clock.parse(data[key]).timestamp() if data.get(key) else time.time()
        return ts, clock.day_of(ts)
    except (ValueError, OverflowError, OSError):
        raise Bad("That time is not valid.") from None


def harden(app):
    app.json.sort_keys = False

    @app.errorhandler(Bad)
    def bad(err):
        return jsonify(error=str(err)), 400

    @app.errorhandler(accounts.Refused)
    def refused(err):
        return jsonify(error=str(err)), 400

    @app.errorhandler(HTTPException)
    def http_error(err):
        return jsonify(error=err.description), err.code

    @app.after_request
    def headers(res):
        res.headers["X-Content-Type-Options"] = "nosniff"
        res.headers["X-HealthDash"] = VERSION  # tells the companion app that it is really talking to us
        res.headers["Referrer-Policy"] = "no-referrer"
        res.headers["Content-Security-Policy"] = (
            "default-src 'self'; style-src 'self'; img-src 'self' data:; "
            "frame-ancestors 'self'; base-uri 'none'; form-action 'none'")
        res.headers["Cache-Control"] = "no-cache" if request.path.startswith("/static") else "no-store"
        return res


# ---- phone endpoint ----

def hook_app():
    app = Flask("hook", static_folder=None)
    harden(app)

    @app.get("/ping")
    def ping():
        return jsonify(status="ok")

    # What the QR code for the companion app opens: many cameras follow only web links, so this page hands over to
    # the app. The code is behind the # and is never sent here.
    @app.get("/pair")
    def pair_page():
        return send_from_directory(STATIC, "pair.html")

    @app.get("/pair.js")
    def pair_script():
        return send_from_directory(STATIC, "pair.js")

    # Paired phones get the same API as the dashboard, but nothing here signs anybody in.
    app.wsgi_app = ApiOnly(app.wsgi_app, ui_app(phones_only=True).wsgi_app)
    return app


class ApiOnly:
    """Hands /api/ to the second app."""

    def __init__(self, rest, api):
        self.rest, self.api = rest, api

    def __call__(self, environ, start_response):
        return (self.api if environ["PATH_INFO"].startswith("/api/") else self.rest)(environ, start_response)


# ---- dashboard ----

def ui_app(phones_only=False):
    app = Flask("healthdash", static_folder=None)
    app.config["MAX_CONTENT_LENGTH"] = (48 if phones_only else 1) * 1024 * 1024  # a month of health data
    harden(app)

    def ha_login():
        """(id, name) if Home Assistant has already signed this person in, else None."""
        if DEV:
            return request.headers.get("X-Remote-User-Id", "dev"), "Dev"
        if not accounts.HA_APP or request.remote_addr != INGRESS_PROXY:
            return None  # anybody can send these headers; only the ingress proxy is believed
        ha_id = request.headers.get("X-Remote-User-Id")
        if not ha_id:
            abort(403, "Home Assistant did not say who you are.")
        return ha_id, (request.headers.get("X-Remote-User-Display-Name")
                       or request.headers.get("X-Remote-User-Name") or "")

    @app.before_request
    def who():
        if not request.path.startswith("/api/"):
            return None
        # Other sites cannot send this header without permission, so they cannot act with somebody's cookie.
        if request.method not in ("GET", "HEAD") and request.headers.get("X-Requested-With") != "HealthDash":
            abort(403, "This request did not come from HealthDash.")
        g.ha = g.cookie = None
        g.by_password = False
        kind, _, token = request.headers.get("Authorization", "").partition(" ")
        g.phone = kind == "Bearer"
        if g.phone or phones_only:
            g.user = accounts.by_session(token if g.phone else None, device=True)
        else:
            g.ha = ha_login()
            g.cookie = request.cookies.get(accounts.COOKIE)
            g.user = accounts.by_session(g.cookie, g.ha and g.ha[0])
            g.by_password = bool(g.user)
            if not g.user and g.ha:
                g.user = db.ensure_user(*g.ha)
        if request.path == "/api/pair" or (request.path in ("/api/login", "/api/setup") and not phones_only):
            return None
        if not g.user:
            with db.ro() as con:
                first = not accounts.HA_APP and not accounts.anyone(con)
            return jsonify(error="Please sign in.", setup=first and not phones_only), 401
        g.uid = g.user["id"]
        # A lost phone must not be able to take over the account.
        if g.phone and request.path.startswith(("/api/password", "/api/people", "/api/phones", "/api/samsung")):
            abort(403, "Do this in HealthDash in a browser.")
        # A page left open while somebody else signed in must not write into their data.
        page = request.headers.get("X-Person")
        if page and page != str(g.uid):
            return jsonify(error="Somebody else has signed in on this browser."), 409
        return None

    def signed_in(con, uid):
        res = jsonify(id=uid)
        path = request.headers.get("X-Ingress-Path", "/") if g.ha else "/"
        res.set_cookie(accounts.COOKIE, accounts.start_session(con, uid, g.ha and g.ha[0]),
                       max_age=accounts.SESSION_DAYS * 86400, path=path, httponly=True, samesite="Lax",
                       secure=request.headers.get("X-Forwarded-Proto", request.scheme) == "https")
        return res

    def secret(data, key="password"):
        value = data.get(key)
        return value if isinstance(value, str) else ""

    @app.post("/api/setup")
    def setup():
        data = body()
        with db.tx() as con:
            if accounts.HA_APP or accounts.anyone(con):
                abort(403, "HealthDash is already set up. Please sign in.")
            return signed_in(con, accounts.create(con, text(data, "name", "Name", 60), secret(data)))

    @app.post("/api/login")
    def login():
        data = body()
        user = accounts.verify(text(data, "name", "Name", 60, required=True), secret(data), request.remote_addr)
        accounts.end_session(g.cookie)
        with db.tx() as con:
            return signed_in(con, user["id"])

    # -- paired phones --

    @app.post("/api/phones")
    def pairing_code():
        if phone_port() is None:
            raise Bad("The port for phones is closed. In Home Assistant open Settings, Apps, HealthDash, "
                      "Configuration, and enter a port for 8098/tcp under Network.")
        code = accounts.new_code(g.uid)
        with db.ro() as con:
            base = lan_url(con)
        return jsonify(code=f"{code[:4]}-{code[4:]}", base=base, minutes=accounts.CODE_MINUTES,
                       link=f"healthdash://pair?url={quote(base, safe='')}&code={code}")

    @app.get("/api/phones/qr.svg")
    def pairing_qr():
        code = request.args.get("code", "")
        if not re.fullmatch(r"[A-Z0-9]{4}-[A-Z0-9]{4}", code):
            abort(404)
        with db.ro() as con:
            return qr_image(f"{lan_url(con)}/pair#{code}")

    @app.delete("/api/phones/<int:rid>")
    def unpair(rid):
        with db.tx() as con:
            if not con.execute("DELETE FROM sessions WHERE rowid=? AND user_id=? AND device IS NOT NULL",
                               (rid, g.uid)).rowcount:
                abort(404)
        return jsonify(ok=True)

    @app.post("/api/pair")
    def pair():
        data = body()
        uid = accounts.use_code(text(data, "code", "Code", 40, required=True), request.remote_addr)
        with db.tx() as con:
            user = con.execute("SELECT id,name FROM users WHERE id=?", (uid,)).fetchone() or abort(404)
            token = accounts.start_session(con, uid, device=text(data, "device", "Device", 60) or "Phone")
        return jsonify(id=user["id"], name=user["name"], token=token)

    @app.post("/api/health")
    def health():
        """What the companion app read from Health Connect."""
        return jsonify(ingest.ingest(g.uid, body()))

    # -- the export of Samsung Health --
    # It can be hundreds of megabytes, and Home Assistant passes on 16 MB at once, so it arrives in pieces.

    def importing(first):
        request.max_content_length = 12 * 1024 * 1024
        if samsung.busy(g.uid):
            raise Bad("An import is already running.")
        file = samsung.path(g.uid)
        if first:
            samsung.discard(g.uid)
        elif not os.path.exists(file):
            raise Bad("The upload was interrupted. Please start again.")
        elif os.path.getsize(file) > samsung.LIMIT:
            samsung.discard(g.uid)
            raise Bad("That is more than 2 GB. Choose the folder instead: then only what is needed is uploaded.")
        return file

    @app.post("/api/samsung/piece")
    def import_piece():
        at = request.args.get("at", type=int)
        file = importing(at == 0)
        with open(file, "ab") as f:
            if f.tell() != at:
                raise Bad("The upload was interrupted. Please start again.")
            f.write(request.get_data())
        return jsonify(ok=True)

    @app.post("/api/samsung")
    def import_start():
        importing(False)
        samsung.start(g.uid)
        return jsonify(ok=True)

    @app.get("/api/samsung")
    def import_status():
        with db.ro() as con:
            return jsonify(status=samsung.status(con, g.uid))

    @app.delete("/api/samsung")
    def import_remove():
        if samsung.busy(g.uid):
            raise Bad("An import is already running.")
        samsung.remove(g.uid)
        return jsonify(ok=True)

    @app.post("/api/unpair")
    def unpair_self():
        accounts.end_session(request.headers.get("Authorization", "").partition(" ")[2])
        return jsonify(ok=True)

    @app.post("/api/logout")
    def logout():
        accounts.end_session(g.cookie)
        res = jsonify(ok=True)
        res.delete_cookie(accounts.COOKIE, path=request.headers.get("X-Ingress-Path", "/") if g.ha else "/")
        return res

    @app.put("/api/password")
    def own_password():
        data = body()
        # Signed in through Home Assistant counts as proof; that is also the way back after forgetting it.
        if g.by_password:
            accounts.verify(g.user["login"], secret(data, "old"), request.remote_addr)
        with db.tx() as con:
            accounts.set_password(con, g.uid, text(data, "name", "Name", 60), secret(data), keep=g.cookie)
        return jsonify(ok=True)

    # -- people, for the account that manages them --

    def managed(con, pid):
        if not g.user["is_admin"]:
            abort(403, "Only the person who set up HealthDash can do this.")
        if pid == g.uid:
            raise Bad("This is your own account.")
        return con.execute("SELECT * FROM users WHERE id=?", (pid,)).fetchone() or abort(404)

    @app.post("/api/people")
    def add_person():
        data = body()
        if not g.user["is_admin"]:
            abort(403, "Only the person who set up HealthDash can do this.")
        with db.tx() as con:
            return jsonify(id=accounts.create(con, text(data, "name", "Name", 60), secret(data)))

    @app.put("/api/people/<int:pid>")
    def reset_person(pid):
        data = body()
        with db.tx() as con:
            managed(con, pid)
            accounts.set_password(con, pid, text(data, "name", "Name", 60), secret(data))
        return jsonify(ok=True)

    @app.delete("/api/people/<int:pid>")
    def remove_person(pid):
        with db.tx() as con:
            managed(con, pid)
            con.execute("DELETE FROM users WHERE id=?", (pid,))
        return jsonify(ok=True)

    @app.get("/")
    def index():
        return send_from_directory(STATIC, "index.html")

    @app.get("/static/<path:name>")
    def static_file(name):
        return send_from_directory(STATIC, name)

    def lan_url(con):
        url = db.get_setting(con, g.uid, "lan_url")
        if url:
            # Entered before the port was changed in Home Assistant.
            parts = urlsplit(url)
            if parts.scheme == "http" and parts.port == HOOK_PORT and phone_port() not in (None, HOOK_PORT):
                url = f"http://{parts.netloc.rpartition(':')[0]}:{phone_port()}{parts.path}"
            return url
        return own_url()

    def own_url():
        host = hass_host() if accounts.HA_APP else urlsplit(f"//{request.host}").hostname
        return f"http://{f'[{host}]' if ':' in host else host}:{phone_port() or HOOK_PORT}"

    @app.get("/api/me")
    def me():
        with db.ro() as con:
            get = lambda k, d=None: db.get_setting(con, g.uid, k, d)
            people = [{"id": u["id"], "name": u["name"], "login": u["login"], "ha": not u["ha_id"].startswith("local:")}
                      for u in con.execute("SELECT * FROM users WHERE id!=? ORDER BY name COLLATE NOCASE", (g.uid,))]
            return jsonify(
                id=g.uid, name=g.user["name"], login=g.user["login"], by_password=g.by_password,
                in_ha=bool(g.ha), people=people if g.user["is_admin"] and not g.phone else None,
                phones=[dict(r) for r in con.execute(
                    "SELECT rowid AS id,device,seen FROM sessions WHERE user_id=? AND device IS NOT NULL "
                    "ORDER BY seen DESC", (g.uid,))], today=clock.today(), version=VERSION,
                goals=get("goals"), modules=get("modules"),
                types=activities.TYPES, auto=stats.auto(con, g.uid), meals=MEALS,
                hevy={"connected": bool(get("hevy_key")), "status": get("hevy_status")},
                phone={"base": lan_url(con), "status": get("hc_status")},
                samsung=samsung.status(con, g.uid),
                hass={"available": hass.available(), "map": get("ha_map"), "status": get("ha_status"),
                      "weight_tolerance": get("weight_tolerance"),
                      "metrics": {k: v[0] for k, v in hass.METRICS.items()}})

    @app.put("/api/settings")
    def save_settings():
        data = body()
        with db.tx() as con:
            if "goals" in data:
                src = {**db.get_setting(con, g.uid, "goals"), **data["goals"]}
                goals = {"steps": num(src, "steps", "Steps goal", 0, 200000),
                         "active_min": num(src, "active_min", "Workout minutes goal", 0, 1440),
                         "sleep_h": num(src, "sleep_h", "Sleep goal", 0, 24),
                         "water_ml": num(src, "water_ml", "Water goal", 0, 20000),
                         "kcal": num(src, "kcal", "Calorie goal", 0, 20000),
                         "protein": num(src, "protein", "Protein goal", 0, 1000),
                         "carbs": num(src, "carbs", "Carbs goal", 0, 2000, required=False),
                         "fat": num(src, "fat", "Fat goal", 0, 1000, required=False),
                         "weight": num(src, "weight", "Target weight", 20, 500, required=False)}
                db.set_setting(con, g.uid, "goals", goals)
            if "modules" in data:
                db.set_setting(con, g.uid, "modules", {k: bool(data["modules"].get(k))
                                                       for k in db.DEFAULTS["modules"]})
            if "lan_url" in data:
                url = text(data, "lan_url", "Address").rstrip("/")
                parts = urlsplit(url)
                if url and (parts.scheme not in ("http", "https") or not parts.hostname):
                    raise Bad("The address must start with http:// or https://")
                try:
                    parts.port
                except ValueError:
                    raise Bad("The port in that address is not valid.") from None
                # The address found by itself is not fixed, so that it follows a later change of the port.
                db.set_setting(con, g.uid, "lan_url", "" if url == own_url() else url)
            if "ha_map" in data:
                db.set_setting(con, g.uid, "ha_map", {
                    k: str(v) for k, v in data["ha_map"].items()
                    if k in hass.METRICS and str(v).startswith(("sensor.", "input_number.")) and "/" not in str(v)})
                db.set_setting(con, g.uid, "weight_tolerance",
                               num(data, "weight_tolerance", "Weight tolerance", 0, 200))
        if data.get("ha_map"):
            hass.poll(g.uid)
        return me()

    # -- reading --

    @app.get("/api/day")
    def day_view():
        with db.ro() as con:
            return jsonify(day_data(con, a_day(request.args.get("date"))))

    @app.get("/api/sync")
    def snapshot():
        """Everything the companion app shows offline, keyed by the address it would have asked for."""
        today = clock.today()
        with db.ro() as con:
            days = {f"day:{d}": day_data(con, d) for d in clock.days(clock.shift(today, -29), today)}
            recent = activities.fetch(con, g.uid, "AND a.day>=?", (clock.shift(today, -29),))
            return jsonify({
                "me": me().get_json(), "habits": list_habits().get_json(), "nutrition": nutrition.view(con, g.uid),
                "food/recent": recent_food().get_json(), "trends?days=30": trends.wall(con, g.uid, 30),
                "training?days=30": training().get_json(), **days,
                **{f"activities/{a['id']}": {**a, "sets": sets_of(con, a["id"])} for a in recent}})

    def day_data(con, day):
        # The last seven days stay where they are while one of them is chosen; an older day is in the middle.
        today = clock.today()
        end = today if day >= clock.shift(today, -6) else clock.shift(day, 3)
        week = clock.days(clock.shift(end, -6), end)
        habit_rows = stats.habits(con, g.uid, day)
        strip = []
        for d in week:
            # Days before a habit existed count only where something was logged afterwards.
            due = [h for h in habit_rows if not h["per_week"] and h["weekdays"] >> clock.weekday(d) & 1
                   and (h["created_day"] <= d or h["history"].get(d)) and d not in h["passes"]]
            strip.append({"day": d, "due": len(due),
                          "done": sum(h["history"].get(d, [0, False])[1] for h in due)})
        for h in habit_rows:
            del h["history"], h["passes"]
        summary = stats.daily(con, g.uid, day, day)[day]
        last = {}
        for kind in ("weight", "body_fat"):
            row = con.execute("SELECT id,value,day FROM samples WHERE user_id=? AND type=? AND day<=? "
                              "ORDER BY ts DESC LIMIT 1", (g.uid, kind, day)).fetchone()
            last[kind] = dict(row) if row else None
        args = (g.uid, day)
        return dict(
            day=day, today=today, summary=summary, ratings=ratings.of_day(summary, ratings.person(con, g.uid)), last=last, strip=strip, habits=habit_rows,
            activities=activities.fetch(con, g.uid, "AND a.day=?", (day,)),
            water=[dict(r) for r in con.execute(
                "SELECT id,ts,ml,source FROM water WHERE user_id=? AND day=? ORDER BY ts DESC", args)],
            food=[dict(r) for r in con.execute(
                "SELECT id,ts,meal,name,kcal,protein,carbs,fat,source FROM food WHERE user_id=? AND day=? "
                "ORDER BY ts", args)],
            sleep=[dict(r) for r in con.execute(
                "SELECT id,source,start_ts,end_ts FROM sleep WHERE user_id=? AND day=? ORDER BY start_ts", args)])

    def span(limit=1100):
        try:
            days = min(max(int(request.args.get("days", 30)), 1), limit)
        except ValueError:
            raise Bad("days must be a whole number.") from None
        today = clock.today()
        return clock.shift(today, 1 - days), today

    def trend_days():
        return None if request.args.get("days") == "all" else len(clock.days(*span()))

    @app.get("/api/trends")
    def trend_wall():
        with db.ro() as con:
            return jsonify(trends.wall(con, g.uid, trend_days()))

    @app.get("/api/trends/<metric>")
    def trend_detail(metric):
        if metric not in trends.METRICS:
            abort(404)
        with db.ro() as con:
            return jsonify(trends.detail(con, g.uid, metric, trend_days()))

    # -- nutrition --

    @app.get("/api/nutrition")
    def nutrition_view():
        with db.ro() as con:
            return jsonify(nutrition.view(con, g.uid))

    @app.put("/api/nutrition")
    def save_energy():
        data = body()
        pick = lambda key, options, label: data.get(key) if data.get(key) in options else _bad(f"Pick {label}.")
        aim = pick("aim", nutrition.AIMS, "what you want to do")
        birth = a_day(data.get("birth") or _bad("Date of birth is missing."))
        if not 0 <= nutrition.age(birth) <= 110:
            raise Bad("That date of birth is not valid.")
        details = {"sex": pick("sex", nutrition.FLOOR, "the sex to use in the formula"), "birth": birth,
                   "height": num(data, "height", "Height", 100, 250),
                   "activity": pick("activity", nutrition.ACTIVITY, "how active you are"),
                   "formula": pick("formula", ("mifflin", "katch"), "a formula"), "aim": aim,
                   "rate": num(data, "rate", "Pace", .05, 1) if nutrition.AIMS[aim] else 0}
        typed = {"weight": num(data, "weight", "Weight", 20, 500),
                 "body_fat": num(data, "body_fat", "Body fat", 3, 70, required=False)}
        with db.tx() as con:
            for kind, value in typed.items():
                known = nutrition.latest(con, g.uid, kind)
                if value and not (known and abs(known["value"] - value) < .06):  # the form shows one decimal
                    ingest.put_sample(con, g.uid, kind, uuid.uuid4().hex, "manual", time.time(), clock.today(), value)
            db.set_setting(con, g.uid, "energy", details)
            result = nutrition.current(con, g.uid)
            if result.get("problem"):
                raise Bad(result["problem"])  # nothing is saved
            return jsonify(nutrition.view(con, g.uid))

    @app.get("/api/training")
    def training():
        d0, d1 = span()
        with db.ro() as con:
            return jsonify(start=d0, end=d1,
                           activities=activities.fetch(con, g.uid, "AND a.day BETWEEN ? AND ?", (d0, d1)),
                           **stats.strength(con, g.uid, d0, d1))

    @app.get("/api/lift")
    def lift():
        with db.ro() as con:
            return jsonify(points=stats.lift_history(con, g.uid, request.args.get("exercise", "")))

    # -- workouts --

    def activity_fields(data):
        kind = data.get("type")
        if kind not in activities.TYPES:
            raise Bad("Pick a workout type.")
        ts, day = moment(data)
        km = num(data, "distance_km", "Distance", 0, 2000, required=False)
        return dict(type=kind, title=text(data, "title", "Title") or activities.TYPES[kind], start_ts=ts, day=day,
                    duration_s=num(data, "minutes", "Duration", 1, 2880) * 60,
                    distance_m=km * 1000 if km else None,
                    calories=num(data, "calories", "Calories", 0, 20000, required=False),
                    avg_hr=num(data, "avg_hr", "Average heart rate", 25, 250, required=False),
                    notes=text(data, "notes", "Notes", 4000))

    def own_activity(con, aid):
        row = con.execute("SELECT * FROM activities WHERE id=? AND user_id=?", (aid, g.uid)).fetchone()
        return row or abort(404)

    @app.post("/api/activities")
    def add_activity():
        fields = activity_fields(body())
        with db.tx() as con:
            aid = activities.upsert(con, g.uid, "manual", entry_id(), **fields)
            activities.mark_duplicates(con, g.uid, fields["day"], fields["day"])
        return jsonify(id=aid)

    @app.get("/api/activities/<int:aid>")
    def one_activity(aid):
        with db.ro() as con:
            own_activity(con, aid)
            found = activities.fetch(con, g.uid, "AND a.id=?", (aid,)) or abort(404)
            return jsonify(**found[0], sets=sets_of(con, aid))

    def sets_of(con, aid):
        return [dict(r) for r in con.execute(
            "SELECT ex_idx,exercise,kind,weight_kg,reps,distance_m,duration_s,rpe FROM sets "
            "WHERE activity_id=? ORDER BY ex_idx,set_idx", (aid,))]

    @app.put("/api/activities/<int:aid>")
    def edit_activity(aid):
        fields = activity_fields(body())
        with db.tx() as con:
            row = own_activity(con, aid)
            if row["source"] != "manual":
                raise Bad("Imported workouts are edited in the app they came from.")
            if row["edited"] > made_at():
                return jsonify(ok=True, kept=True)
            activities.upsert(con, g.uid, "manual", row["ext_id"], **fields)
            con.execute("UPDATE activities SET edited=? WHERE id=?", (made_at(), aid))
            activities.mark_duplicates(con, g.uid, min(row["day"], fields["day"]), max(row["day"], fields["day"]))
        return jsonify(ok=True)

    @app.delete("/api/activities/<int:aid>")
    def delete_activity(aid):
        with db.tx() as con:
            row = own_activity(con, aid)
            if row["edited"] > made_at():
                return jsonify(ok=True, kept=True)
            if row["source"] == "manual":
                con.execute("DELETE FROM activities WHERE id=?", (aid,))
            else:  # hidden, not deleted: the next sync would bring it back
                con.execute("UPDATE activities SET hidden=1 WHERE id=?", (aid,))
            activities.mark_duplicates(con, g.uid, row["day"], row["day"])
        return jsonify(ok=True)

    # -- water, food, body, sleep --

    @app.post("/api/water")
    def add_water():
        data = body()
        ml, (ts, day) = num(data, "ml", "Amount", 1, 10000), moment(data)
        with db.tx() as con:
            cur = con.execute("INSERT INTO water (user_id,ext_id,source,day,ts,ml) VALUES (?,?,'manual',?,?,?) "
                              "ON CONFLICT (user_id,ext_id) DO UPDATE SET ml=ml RETURNING id",
                              (g.uid, entry_id(), day, ts, ml))
            return jsonify(id=cur.fetchone()[0])

    @app.put("/api/water/<int:rid>")
    def edit_water(rid):
        data = body()
        ml, (ts, day) = num(data, "ml", "Amount", 1, 10000), moment(data)
        with db.tx() as con:
            row = con.execute("SELECT source,edited FROM water WHERE id=? AND user_id=?", (rid, g.uid)).fetchone() or abort(404)
            if row["source"] != "manual":
                raise Bad("This entry came from Samsung Health. Correct it there.")
            if row["edited"] > made_at():
                return jsonify(ok=True, kept=True)
            con.execute("UPDATE water SET ml=?, ts=?, day=?, edited=? WHERE id=?", (ml, ts, day, made_at(), rid))
        return jsonify(ok=True)

    @app.post("/api/food")
    def add_food():
        data = body()
        meal = data.get("meal")
        if meal not in MEALS:
            raise Bad("Pick a meal.")
        ts, day = moment(data)
        macros = [num(data, k, k.capitalize(), 0, 5000, required=False) for k in ("protein", "carbs", "fat")]
        kcal = num(data, "kcal", "Calories", 0, 20000, required=False)
        if kcal is None:
            if not any(macros):
                raise Bad("Enter calories, or at least one of protein, carbs and fat.")
            p, c, f = (m or 0 for m in macros)
            kcal = 4 * p + 4 * c + 9 * f
        with db.tx() as con:
            cur = con.execute(
                "INSERT INTO food (user_id,ext_id,source,day,ts,meal,name,kcal,protein,carbs,fat) "
                "VALUES (?,?,'manual',?,?,?,?,?,?,?,?) ON CONFLICT (user_id,ext_id) DO UPDATE SET kcal=kcal RETURNING id",
                (g.uid, entry_id(), day, ts, meal, text(data, "name", "Name", required=True), kcal, *macros))
            return jsonify(id=cur.fetchone()[0])

    @app.get("/api/food/recent")
    def recent_food():
        with db.ro() as con:
            return jsonify(foods=[dict(r) for r in con.execute(
                "SELECT name,meal,kcal,protein,carbs,fat,MAX(ts) AS ts,COUNT(*) AS n FROM food "
                "WHERE user_id=? AND name!='' GROUP BY name COLLATE NOCASE ORDER BY ts DESC LIMIT 200", (g.uid,))])

    @app.post("/api/body")
    def add_body():
        data = body()
        limits = {"weight": ("Weight", 20, 500), "body_fat": ("Body fat", 1, 80), "resting_hr": ("Resting heart rate", 20, 200)}
        ts, day = moment(data)
        values = {k: num(data, k, *limits[k], required=False) for k in limits}
        if not any(values.values()):
            raise Bad("Enter at least one value.")
        with db.tx() as con:
            for metric, value in values.items():
                if value:
                    ingest.put_sample(con, g.uid, metric, entry_id(), "manual", ts, day, value)
        return jsonify(ok=True)

    @app.post("/api/sleep")
    def add_sleep():
        data = body()
        start, _ = moment(data, "start")
        end, day = moment(data, "end")
        if not (data.get("start") and data.get("end")) or not 0 < end - start <= 24 * 3600:
            raise Bad("Waking up must be after going to bed, within 24 hours.")
        with db.tx() as con:
            con.execute("INSERT INTO sleep (user_id,ext_id,source,day,start_ts,end_ts) VALUES (?,?,'manual',?,?,?) "
                        "ON CONFLICT (user_id,ext_id) DO NOTHING", (g.uid, entry_id(), day, start, end))
        return jsonify(ok=True)

    @app.delete("/api/<any(water,food,sleep,samples):table>/<int:rid>")
    def delete_row(table, rid):
        with db.tx() as con:
            row = con.execute(f"SELECT * FROM {table} WHERE id=? AND user_id=?", (rid, g.uid)).fetchone() or abort(404)
            if "edited" in row.keys() and row["edited"] > made_at():
                return jsonify(ok=True, kept=True)
            con.execute(f"DELETE FROM {table} WHERE id=?", (rid,))
        return jsonify(ok=True)

    # -- habits --

    def reminder(r):
        """{"times": ["08:00", ...]} or {"every": 120, "from": "09:00", "to": "21:00"}, as json; None for no reminders."""
        if not r:
            return None
        if not isinstance(r, dict):
            raise Bad("Pick when to be reminded.")

        def hhmm(v):
            if not isinstance(v, str) or not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", v, re.ASCII):
                raise Bad("Enter the time of every reminder.")
            return v

        if "every" in r:
            out = {"every": int(num(r, "every", "Every", 15, 720)), "from": hhmm(r.get("from")), "to": hhmm(r.get("to"))}
            if out["from"] >= out["to"]:
                raise Bad("The last reminder has to be later than the first.")
        else:
            times = r.get("times")
            if not isinstance(times, list) or not 1 <= len(times) <= 48:
                raise Bad("Add at least one time for the reminder.")
            out = {"times": sorted({hhmm(t) for t in times})}
        return json.dumps(out)

    def habit_fields(data):
        kind = data.get("kind")
        if kind not in ("check", "count", "auto"):
            raise Bad("Pick how the habit is tracked.")
        metric = data.get("metric") if kind == "auto" else None
        if kind == "auto":
            with db.ro() as con:
                auto = stats.auto(con, g.uid)
            if not isinstance(metric, str) or metric not in auto:
                raise Bad("Pick what the habit follows.")
        per_week = num(data, "per_week", "Times per week", 1, 7, required=False)
        weekdays = int(num(data, "weekdays", "Days", 0, 127, required=False) or 0)
        if not per_week and not weekdays:
            raise Bad("Pick at least one day.")
        return dict(name=text(data, "name", "Name", 80, required=True), icon=text(data, "icon", "Icon", 8),
                    kind=kind, metric=metric, at_most=int(bool(data.get("at_most")) and kind != "check"),
                    target=1 if kind == "check" else num(data, "target", "Target", 0.01, 1e6),
                    unit=auto[metric][1] if metric else text(data, "unit", "Unit", 20),
                    weekdays=weekdays or 127, per_week=int(per_week) if per_week else None,
                    # A phone app from before there were reminders does not send any: keep them.
                    **({"remind": reminder(data["remind"])} if "remind" in data else {}))

    def own_habit(con, hid):
        return con.execute("SELECT * FROM habits WHERE id=? AND user_id=?", (hid, g.uid)).fetchone() or abort(404)

    @app.get("/api/habits")
    def list_habits():
        with db.ro() as con:
            return jsonify(today=clock.today(), habits=stats.habits(con, g.uid, clock.today(), archived=True))

    @app.post("/api/habits")
    def add_habit():
        f = habit_fields(body())
        with db.tx() as con:
            cur = con.execute(
                f"INSERT INTO habits (user_id,created_day,sort,{','.join(f)}) VALUES (?,?,"
                f"(SELECT COALESCE(MAX(sort),0)+1 FROM habits WHERE user_id=?),{','.join('?' * len(f))})",
                (g.uid, clock.today(), g.uid, *f.values()))
            return jsonify(id=cur.lastrowid)

    @app.put("/api/habits/<int:hid>")
    def edit_habit(hid):
        f = habit_fields(body())
        with db.tx() as con:
            old = own_habit(con, hid)
            con.execute(f"UPDATE habits SET {','.join(k + '=?' for k in f)} WHERE id=?", (*f.values(), hid))
            # Days ticked off or counted before stay done when the habit becomes automatic, and the other way round.
            if f["kind"] == "auto" and old["kind"] != "auto":
                con.execute("UPDATE habit_logs SET hand=(value>0 AND CASE WHEN ? THEN value<=? ELSE value>=? END) "
                            "WHERE habit_id=?", (old["at_most"], old["target"], old["target"], hid))
            elif f["kind"] == "check" and old["kind"] == "auto":
                con.execute("UPDATE habit_logs SET value=1 WHERE habit_id=? AND hand=1 AND value=0", (hid,))
        return jsonify(ok=True)

    @app.post("/api/habits/<int:hid>/archive")
    def archive_habit(hid):
        flag = int(bool(body().get("archived")))
        with db.tx() as con:
            own_habit(con, hid)
            con.execute("UPDATE habits SET archived=? WHERE id=?", (flag, hid))
        return jsonify(ok=True)

    @app.post("/api/habits/order")
    def order_habits():
        ids = body().get("ids")
        if not isinstance(ids, list):
            raise Bad("Expected a list of habits.")
        with db.tx() as con:
            con.executemany("UPDATE habits SET sort=? WHERE id=? AND user_id=?",
                            [(i, hid, g.uid) for i, hid in enumerate(ids) if isinstance(hid, int)])
        return jsonify(ok=True)

    @app.delete("/api/habits/<int:hid>")
    def delete_habit(hid):
        with db.tx() as con:
            own_habit(con, hid)
            con.execute("DELETE FROM habits WHERE id=?", (hid,))
        return jsonify(ok=True)

    @app.post("/api/habits/<int:hid>/log")
    def log_habit(hid):
        data = body()
        day, value = a_day(data.get("date")), num(data, "value", "Value")
        if day > clock.today():
            raise Bad("That day has not happened yet.")
        with db.tx() as con:
            habit = own_habit(con, hid)
            if habit["kind"] == "auto":
                if habit["at_most"]:
                    raise Bad("This habit fills itself in from your data.")
                con.execute("INSERT INTO habit_logs (habit_id,day,value,hand,edited) VALUES (?,?,0,?,?) "
                            "ON CONFLICT DO UPDATE SET hand=excluded.hand, value=CASE WHEN excluded.hand THEN value ELSE 0 END, "
                            "edited=excluded.edited WHERE excluded.edited>=habit_logs.edited", (hid, day, int(value > 0), made_at()))
                return jsonify(ok=True)
            # A cleared habit stays as 0, so that an older change from a phone does not bring it back.
            con.execute("INSERT INTO habit_logs (habit_id,day,value,edited) VALUES (?,?,?,?) "
                        "ON CONFLICT DO UPDATE SET value=excluded.value, edited=excluded.edited "
                        "WHERE excluded.edited>=habit_logs.edited", (hid, day, value, made_at()))
        return jsonify(ok=True)

    @app.post("/api/habits/<int:hid>/protect")
    def protect_streak(hid):
        data = body()
        day, active = a_day(data.get("date")), bool(data.get("on"))
        if day > clock.today():
            raise Bad("That day has not happened yet.")
        with db.tx() as con:
            own_habit(con, hid)
            h = next(h for h in stats.habits(con, g.uid, day, history=30, archived=True) if h["id"] == hid)
            if active and not h["done"] and not h["protected"] and not h["passes_left"]:
                raise Bad(f"The streak of {h['name']} was already protected {stats.PASSES} times in that month.")
            con.execute("INSERT INTO habit_passes (habit_id,day,active,edited) VALUES (?,?,?,?) "
                        "ON CONFLICT DO UPDATE SET active=excluded.active, edited=excluded.edited "
                        "WHERE excluded.edited>=habit_passes.edited", (hid, day, int(active), made_at()))
        return jsonify(ok=True)

    # -- connections --

    @app.put("/api/hevy")
    def connect_hevy():
        key = text(body(), "key", "API key", required=True)
        try:
            hevy.check_key(key)
        except hevy.HevyError as err:
            raise Bad(str(err)) from None
        with db.tx() as con:
            db.set_setting(con, g.uid, "hevy_key", key)
            for k in ("hevy_cursor", "hevy_templates_at", "hevy_status"):
                db.set_setting(con, g.uid, k, None)
        # A first import can take minutes; do not hold the page for it.
        threading.Thread(target=hevy.sync, args=(g.uid,), daemon=True).start()
        return jsonify(ok=True)

    @app.post("/api/hevy/sync")
    def sync_hevy():
        status = hevy.sync(g.uid)
        if not status:
            raise Bad("Hevy is not connected.")
        return jsonify(status)

    @app.delete("/api/hevy")
    def disconnect_hevy():
        with db.tx() as con:
            for k in ("hevy_key", "hevy_cursor", "hevy_status"):
                db.set_setting(con, g.uid, k, None)
        return jsonify(ok=True)

    @app.get("/api/hass/sensors")
    def hass_sensors():
        try:
            return jsonify(sensors=hass.numeric_sensors())
        except (OSError, ValueError, KeyError):
            raise Bad("Home Assistant did not answer. Try again in a minute.") from None

    def qr_image(link):
        out = io.BytesIO()
        segno.make(link, error="l").save(out, kind="svg", scale=5, border=4, dark="#000", light="#fff", xmldecl=False)
        return app.response_class(out.getvalue(), mimetype="image/svg+xml")

    return app


_host = None


def hass_host():
    """The address the phone can reach us on: the host of Home Assistant's internal URL."""
    global _host
    if _host is None and hass.available():
        try:
            _host = urlsplit(hass.core_config().get("internal_url") or "").hostname
        except (OSError, ValueError):
            pass
    return _host or "homeassistant.local"


def phone_port():
    """The port phones reach us on. In Home Assistant that is what is entered for 8098/tcp; None: it is closed."""
    return hass.published_port(HOOK_PORT) if accounts.HA_APP else HOOK_PORT


def options():
    """From the Home Assistant app configuration, or the environment."""
    minutes = os.environ.get("HEVY_SYNC_MINUTES", "")
    out = {"hevy_sync_minutes": max(10, int(minutes)) if minutes.isdigit() else 30}
    if accounts.HA_APP:
        try:
            with open("/data/options.json", encoding="utf-8") as f:
                out.update(json.load(f))
        except FileNotFoundError:
            pass
    return out
