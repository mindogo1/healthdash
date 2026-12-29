"""Energy needs from body details, and what was eaten against the goals.

BMR: Mifflin-St Jeor (1990), or Katch-McArdle when body fat is known. Maintenance is BMR times an activity factor.
A kilogram of body weight is taken as 7700 kcal. All of it is an estimate for healthy adults.
"""
from datetime import date

from . import clock, db, stats

ACTIVITY = {
    "1.2": "Mostly sitting, little exercise",
    "1.375": "Light: exercise 1 to 3 days a week",
    "1.55": "Moderate: exercise 3 to 5 days a week",
    "1.725": "High: hard exercise 6 to 7 days a week",
    "1.9": "Very high: physical job plus training",
}
AIMS = {"lose": -1, "keep": 0, "gain": 1}
RATES = {"lose": (.25, .5, .75, 1), "gain": (.1, .25, .5)}
FLOOR = {"male": 1500, "female": 1200}  # the usual lower limits without medical supervision
MACROS = ("kcal", "protein", "carbs", "fat")


def age(birth):
    b, t = date.fromisoformat(birth), date.fromisoformat(clock.today())
    return t.year - b.year - ((t.month, t.day) < (b.month, b.day))


def mifflin(weight, height, years, sex):
    return 10 * weight + 6.25 * height - 5 * years + (5 if sex == "male" else -161)


def katch(weight, body_fat):
    return 370 + 21.6 * weight * (1 - body_fat / 100)


def energy(details, weight, body_fat=None, target=None):
    """The numbers, or {"problem": why there are none}."""
    years, height, aim = age(details["birth"]), details["height"], details["aim"]
    if years < 18:
        return {"problem": "These formulas are for adults. For someone under 18, ask a doctor or dietitian."}
    if not weight:
        return {"problem": "Enter your weight."}
    formulas = {"mifflin": mifflin(weight, height, years, details["sex"]),
                "katch": katch(weight, body_fat) if body_fat else None}
    bmr = formulas[details["formula"]]
    if bmr is None:
        return {"problem": "Enter your body fat to use the Katch-McArdle formula."}
    keep, bmi = bmr * float(details["activity"]), weight / (height / 100) ** 2
    out = {"age": years, "bmr": bmr, "formulas": formulas, "maintenance": keep, "aim": aim, "limited": False,
           # Protein is planned per kg, which overshoots for a high body weight, so count it up to BMI 30.
           "protein_weight": min(weight, 30 * (height / 100) ** 2)}
    rate = details["rate"] if AIMS[aim] else 0
    if aim == "lose" and bmi < 18.5:
        return {**out, "problem": "Your weight is already below the healthy range for your height, so there is no plan to lose more."}
    if aim == "lose" and rate > weight / 100:
        return {**out, "problem": "That is more than 1% of your weight a week. Pick a slower pace."}
    kcal = keep + AIMS[aim] * rate * 1100
    floor = min(FLOOR[details["sex"]], keep)
    if kcal < floor:
        kcal, out["limited"] = floor, True
        rate = (keep - floor) / 1100
    out.update(kcal=round(kcal / 10) * 10, rate=rate)
    if target and rate and (target - weight) * AIMS[aim] > 0 and target >= 18.5 * (height / 100) ** 2:
        out["weeks"] = abs(target - weight) / rate
    return out


def latest(con, uid, kind):
    row = con.execute("SELECT value,day FROM samples WHERE user_id=? AND type=? ORDER BY ts DESC LIMIT 1",
                      (uid, kind)).fetchone()
    return dict(row) if row else None


def current(con, uid):
    """Energy needs with the newest weight, or None before the details are filled in."""
    details, weight, fat = db.get_setting(con, uid, "energy"), latest(con, uid, "weight"), latest(con, uid, "body_fat")
    if not details:
        return None
    return energy(details, weight and weight["value"], fat and fat["value"], db.get_setting(con, uid, "goals")["weight"])


def gaining(con, uid):
    return (db.get_setting(con, uid, "energy") or {}).get("aim") == "gain"


def view(con, uid):
    today = clock.today()
    days = list(stats.daily(con, uid, clock.shift(today, -28), today, all_day_hr=False).values())
    before, eaten = days[:-1], [d for d in days[-8:-1] if d.get("kcal")]
    steps = [d["steps"] for d in before if d.get("steps")]
    average = {k: sum(d.get(k) or 0 for d in eaten) / len(eaten) for k in MACROS} if eaten else None
    return {"details": db.get_setting(con, uid, "energy"), "goals": db.get_setting(con, uid, "goals"),
            "weight": latest(con, uid, "weight"), "body_fat": latest(con, uid, "body_fat"),
            "energy": current(con, uid), "activity": ACTIVITY, "rates": RATES,
            "today": {k: days[-1].get(k) or 0 for k in MACROS}, "average": average, "average_days": len(eaten),
            "recent": {"steps": sum(steps) / len(steps) if len(steps) >= 7 else None,
                       "workouts": sum(d["workouts"] for d in before) / 4}}
