"""The ranges behind Excellent, Good, Fair and Poor."""
import pytest

from app import clock, db, ingest, ratings
from test_healthdash import api, fresh, user  # noqa: F401

MAN = {"age": 42, "sex": "male", "height": 180}
WOMAN = {"age": 67, "sex": "female", "height": 165}


def level(key, value, who=MAN, estimated=False):
    return ratings.rate(key, value, who, estimated)["level"]


@pytest.mark.parametrize("key,who,expected", [
    ("sleep_h", MAN, {5.9: "poor", 6.5: "fair", 7: "good", 8.9: "good", 9.5: "fair", 10.5: "poor"}),
    ("sleep_h", {**MAN, "age": 22}, {10.5: "fair", 11.5: "poor"}),
    ("sleep_h", WOMAN, {4.5: "poor", 6: "fair", 7.5: "good", 8.5: "fair", 9.5: "poor"}),
    ("resting_hr", MAN, {38: "fair", 52: "excellent", 59.4: "excellent", 60: "good", 85: "fair", 100.4: "fair", 101: "poor"}),
    ("spo2", MAN, {88: "poor", 92.4: "poor", 93: "fair", 94.4: "fair", 94.5: "good", 99: "good"}),
    ("respiratory_rate", MAN, {8: "poor", 11: "fair", 11.8: "good", 20.4: "good", 22: "fair", 25: "poor"}),
    ("steps", MAN, {4000: "poor", 7000: "fair", 9000: "good", 12000: "excellent"}),
    ("steps", WOMAN, {4500: "fair", 7000: "good", 9000: "excellent"}),
    ("active_min", MAN, {30: "poor", 100: "fair", 150: "good", 400: "excellent"}),
    ("vo2_max", MAN, {30: "poor", 35: "fair", 40: "good", 45: "excellent"}),
    ("vo2_max", WOMAN, {17: "poor", 19: "fair", 22: "good", 24: "excellent"}),
    ("body_fat", MAN, {9: "fair", 18: "good", 24: "fair", 28: "poor"}),
    ("body_fat", WOMAN, {22: "fair", 30: "good", 38: "fair", 42: "poor"}),
    ("weight", MAN, {50: "poor", 58: "fair", 75: "good", 90: "fair", 100: "poor"}),
])
def test_levels(key, who, expected):
    assert {v: level(key, v, who) for v in expected} == expected


def test_a_pulse_from_sleep_is_never_excellent():
    assert [level("resting_hr", v, estimated=True) for v in (38, 52, 65, 82)] == ["fair", "good", "fair", "poor"]


def test_every_range_is_complete():
    for who in (MAN, WOMAN, {**MAN, "age": 18}, {**WOMAN, "age": 95}):
        for key in ("sleep_h", "resting_hr", "spo2", "respiratory_rate", "steps", "active_min", "vo2_max", "body_fat", "weight"):
            bands = (ratings._ranges(key, who, False))[0]
            limits = [b[0] for b in bands]
            assert limits[-1] is None and limits[:-1] == sorted(limits[:-1]), key
            if key == "body_fat" and who["age"] >= 80:
                continue
            r = ratings.rate(key, 30, who)
            assert r["ranges"][r["here"]]["level"] == r["level"] and r["notes"] is not None
            assert all(s["url"].startswith("https://") for s in r["sources"])


def test_what_is_not_rated():
    assert ratings.rate("hrv", 40, MAN)["level"] is None and ratings.rate("hrv", 40, MAN)["notes"]
    assert ratings.rate("water_ml", 2000, MAN) is None
    assert ratings.rate("sleep_h", None, MAN) is None
    assert ratings.rate("sleep_h", 8, {**MAN, "age": 15}) is None
    assert ratings.rate("vo2_max", 40, None) == {"level": None, "missing": True}
    assert "not known" in ratings.rate("sleep_h", 8, None)["notes"][0]


def test_ratings_reach_the_pages(user, api):  # noqa: F811
    today = clock.today()
    days = [clock.shift(today, -i) for i in range(4)]
    ingest.ingest(user["id"], {
        "oxygen_saturation": [{"time": d + "T03:00:00Z", "percentage": 96} for d in days],
        "resting_heart_rate": [{"time": d + "T03:00:00Z", "bpm": 55} for d in days],
        "weight": [{"time": today + "T03:00:00Z", "kilograms": 75}]})
    day = api.get(f"/api/day?date={today}").get_json()
    assert day["ratings"] == {"resting_hr": "excellent", "spo2": "good"}
    cards = {c["key"]: c for c in api.get("/api/trends?days=30").get_json()["cards"]}
    assert (cards["spo2"]["level"], cards["resting_hr"]["level"]) == ("good", "excellent")
    assert cards["weight"]["missing"] and cards["weight"]["level"] is None
    with db.tx() as con:
        db.set_setting(con, user["id"], "energy", {"birth": "1984-01-01", "sex": "male", "height": 180, "activity": "1.55",
                                                   "aim": "keep", "rate": 0, "formula": "mifflin"})
    r = api.get("/api/trends/weight?days=30").get_json()["rating"]
    assert r["level"] == "good" and round(r["bmi"], 1) == 23.1
    assert api.get("/api/trends/spo2?days=30").get_json()["rating"]["ranges"][2]["level"] == "good"
