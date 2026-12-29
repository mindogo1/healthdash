"""The real program, started and stopped the way Home Assistant does it."""
import os
import signal
import subprocess
import sys
import time
import urllib.request


def test_stops_cleanly(tmp_path):
    env = {**os.environ, "HEALTHDASH_DEV": "1", "HEALTHDASH_DB": str(tmp_path / "t.db"), "TZ": "Europe/Vilnius"}
    app = subprocess.Popen([sys.executable, "-m", "app.main"], env=env, stderr=subprocess.DEVNULL,
                           cwd=os.path.join(os.path.dirname(__file__), "..", "healthdash"))
    try:
        for _ in range(100):
            try:
                with urllib.request.urlopen("http://127.0.0.1:8099/api/day", timeout=1) as res:
                    assert res.status == 200
                break
            except OSError:
                time.sleep(0.1)
        else:
            raise AssertionError("did not start")
        app.send_signal(signal.SIGTERM)
        assert app.wait(timeout=8) == 0
    finally:
        app.kill()
