"""Start both web servers and the background sync."""
import logging
import os
import signal
import sys
import threading
import time

from waitress import serve

from . import clock, db, hass, hevy, samsung, web

log = logging.getLogger("healthdash")


def background(hevy_minutes):
    next_hevy = 0
    while True:
        with db.ro() as con:
            uids = [r["id"] for r in con.execute("SELECT id FROM users")]
        due = time.time() >= next_hevy
        for uid in uids:
            try:
                if hass.available():
                    hass.poll(uid)
                if due:
                    hevy.sync(uid)
            except Exception:  # keep syncing the other people and the next round
                log.exception("Background sync failed for user %s", uid)
        if due:
            next_hevy = time.time() + hevy_minutes * 60
        time.sleep(300)


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    if not os.environ.get("TZ") and hass.available():
        try:
            clock.set_zone(hass.core_config()["time_zone"])
        except Exception as err:
            log.warning("Could not read the time zone from Home Assistant (%s); using UTC", err)
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))  # how Docker and Home Assistant stop the app
    db.migrate()
    samsung.clean_up()
    opts = web.options()
    log.info("HealthDash %s, database %s, time zone %s", web.VERSION, db.DB_PATH, clock.TZ)
    threading.Thread(target=background, args=(opts["hevy_sync_minutes"],), daemon=True).start()
    threading.Thread(target=serve, args=(web.hook_app(),), daemon=True,
                     kwargs=dict(host="0.0.0.0", port=web.HOOK_PORT, threads=4, ident=None,
                                 max_request_body_size=48 * 1024 * 1024)).start()
    serve(web.ui_app(), host="0.0.0.0", port=8099, threads=8, ident=None)


if __name__ == "__main__":
    main()
