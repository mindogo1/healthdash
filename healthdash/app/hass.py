"""Read health sensors that already exist in Home Assistant (watch steps, smart scale, ...)."""
import json
import logging
import os
import time
import urllib.error
import urllib.request

from . import clock, db, ingest

log = logging.getLogger("healthdash.hass")
# As an app inside Home Assistant the Supervisor gives access. Elsewhere: HASS_URL and a long-lived HASS_TOKEN.
TOKEN = os.environ.get("SUPERVISOR_TOKEN") or os.environ.get("HASS_TOKEN", "")
if os.environ.get("SUPERVISOR_TOKEN"):
    BASE = "http://supervisor/core/api"
else:
    BASE = os.environ.get("HASS_URL", "").rstrip("/") + "/api"

# metric: (label, is a running total for today)
METRICS = {
    "steps": ("Steps today", True), "distance": ("Distance today", True), "floors": ("Floors today", True),
    "active_kcal": ("Active calories today", True), "weight": ("Weight", False), "body_fat": ("Body fat", False),
    "heart_rate": ("Heart rate", False), "resting_hr": ("Resting heart rate", False), "hrv": ("HRV", False),
    "spo2": ("Blood oxygen", False),
}
UNITS = {"km": 1000, "mi": 1609.344, "ft": 0.3048, "lb": 0.45359237, "g": 0.001, "kJ": 0.239006}


def _api(path):
    req = urllib.request.Request(f"{BASE}{path}", headers={"Authorization": f"Bearer {TOKEN}"})
    with urllib.request.urlopen(req, timeout=15) as res:
        return json.load(res)


_ports = None


def published_port(inner):
    """The port of the machine that leads to our own port. Changing it restarts us, so asking once is enough."""
    global _ports
    if _ports is None:
        for name in ("addons", "apps"):  # apps were called add-ons
            req = urllib.request.Request(f"http://supervisor/{name}/self/info", headers={"Authorization": f"Bearer {TOKEN}"})
            try:
                with urllib.request.urlopen(req, timeout=10) as res:
                    _ports = json.load(res)["data"]["network"] or {}
                break
            except (OSError, ValueError, KeyError, TypeError) as err:
                log.warning("Could not read our port from Home Assistant: %s", err)
        else:
            return inner
    return _ports.get(f"{inner}/tcp")


def available():
    return bool(TOKEN) and BASE.startswith("http")


def core_config():
    return _api("/config")


def numeric_sensors():
    out = []
    for s in _api("/states"):
        if not s["entity_id"].startswith(("sensor.", "input_number.")):
            continue
        attrs = s.get("attributes", {})
        if not attrs.get("unit_of_measurement") and "state_class" not in attrs:
            continue
        out.append({"id": s["entity_id"], "name": attrs.get("friendly_name") or s["entity_id"],
                    "state": s["state"], "unit": attrs.get("unit_of_measurement", "")})
    return sorted(out, key=lambda e: e["name"].lower())


def poll(uid):
    with db.ro() as con:
        mapping = db.get_setting(con, uid, "ha_map")
        tolerance = db.get_setting(con, uid, "weight_tolerance")
        last = con.execute("SELECT value FROM samples WHERE user_id=? AND type='weight' ORDER BY ts DESC LIMIT 1",
                           (uid,)).fetchone()
    result = {}
    for metric, entity in mapping.items():
        if metric not in METRICS or not entity:
            continue
        try:
            state = _api(f"/states/{entity}")
            value = float(state["state"]) * UNITS.get(state["attributes"].get("unit_of_measurement"), 1)
        except (urllib.error.URLError, TimeoutError, OSError) as err:
            result[metric] = f"Cannot read {entity}: {getattr(err, 'reason', err)}"
            continue
        except (KeyError, ValueError):
            result[metric] = "Waiting: the sensor has no value right now"
            continue
        ts = clock.parse(state["last_changed"]).timestamp()
        day = clock.day_of(ts)
        if metric == "weight" and tolerance:
            if last is None:
                result[metric] = "Log your weight once by hand first, so readings of other people can be ignored"
                continue
            if abs(value - last["value"]) > tolerance:
                result[metric] = f"Ignored {value:.1f} kg: more than {tolerance:g} kg from your last weight"
                continue
        # A total keeps one row per day (the latest value); a reading keeps one per change.
        key = f"ha:{day}" if METRICS[metric][1] else f"ha:{ts:.0f}"
        with db.tx() as con:
            ingest.put_sample(con, uid, metric, key, "home_assistant", ts, day, value)
        result[metric] = "ok"
    if result:
        with db.tx() as con:
            db.set_setting(con, uid, "ha_status", {"at": time.time(), "metrics": result})
    return result
