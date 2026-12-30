"""How a measurement compares with published ranges for healthy adults.

Every range names its source. Where a source gives only a normal range, there is no "excellent": more than normal is not
better. The words, and the lines a source does not draw itself (steps, breathing), are HealthDash's. Not a diagnosis.
"""
from . import db, nutrition

NSF = ("National Sleep Foundation, 2015", "https://pubmed.ncbi.nlm.nih.gov/29073412/")
PULSE = ("American Heart Association", "https://www.heart.org/en/health-topics/high-blood-pressure/the-facts-about-high-blood-pressure/all-about-heart-rate-pulse")
PULSE_RISK = ("Zhang et al., CMAJ 2016: 46 studies, 1.2 million people", "https://pmc.ncbi.nlm.nih.gov/articles/PMC4754196/")
OXYGEN = ("Cleveland Clinic", "https://my.clevelandclinic.org/health/diagnostics/pulse-oximetry")
OXYGEN_SLEEP = ("Gries and Brooks, Chest 1996: oxygen during sleep", "https://pubmed.ncbi.nlm.nih.gov/8989066/")
BREATHS = ("Royal College of Physicians, NEWS2", "https://www.rcp.ac.uk/resources/national-early-warning-score-news-2/")
BREATHS_SLEEP = ("Natarajan et al., 2021: 10,000 people asleep", "https://pmc.ncbi.nlm.nih.gov/articles/PMC8443549/")
BMI = ("BMI categories, CDC and WHO", "https://www.cdc.gov/bmi/adult-calculator/bmi-categories.html")
FAT = ("Gallagher et al., 2000", "https://pubmed.ncbi.nlm.nih.gov/10966886/")
FITNESS = ("FRIEND registry, Kaminsky et al., 2015", "https://pmc.ncbi.nlm.nih.gov/articles/PMC4919021/")
STEPS = ("Paluch et al., Lancet Public Health 2022: 15 studies", "https://pmc.ncbi.nlm.nih.gov/articles/PMC9289978/")
MOVE = ("World Health Organization, 2020", "https://pmc.ncbi.nlm.nih.gov/articles/PMC7719906/")
HRV = ("Voss et al., 2015: 1,906 healthy people", "https://pmc.ncbi.nlm.nih.gov/articles/PMC4378923/")

# Measured VO2 max on a treadmill: 25th, 50th and 75th percentile for each decade from 20 to 79.
VO2 = {"male": ((40.1, 48.0, 55.2), (35.9, 42.4, 49.2), (31.9, 37.8, 45.0), (27.1, 32.6, 39.7), (23.7, 28.2, 34.5),
                (20.4, 24.4, 30.4)),
       "female": ((30.5, 37.6, 44.7), (25.3, 30.2, 36.1), (22.1, 26.7, 32.4), (19.9, 23.4, 27.6), (17.2, 20.0, 23.8),
                  (15.6, 18.3, 20.8))}
# Body fat: where healthy, high and very high begin, for 20 to 39, 40 to 59 and 60 to 79.
BODY_FAT = {"male": ((8, 20, 25), (11, 22, 28), (13, 25, 30)), "female": ((21, 33, 39), (23, 34, 40), (24, 36, 42))}
SEEK = "If it stays like this, or you feel unwell, ask a doctor."
WRIST = "A watch is not a medical device: single low readings are common, often from a loose strap or cold hands."


def person(con, uid):
    d = db.get_setting(con, uid, "energy")
    return {"age": nutrition.age(d["birth"]), "sex": d["sex"], "height": d["height"]} if d else None


def _ranges(key, who, estimated):
    """(bands, sources, notes); a band is (up to but not including, level, label). None if there is no range."""
    years = who["age"] if who else 40
    unsure = [] if who else ["Your age is not known, so this uses the range for adults under 60."]
    if key == "sleep_h":
        if years >= 65:
            bands = [(5, "poor", "Under 5 h"), (7, "fair", "5 to 7 h"), (8, "good", "7 to 8 h"), (9, "fair", "8 to 9 h"),
                     (None, "poor", "Over 9 h")]
        else:
            top = 11 if years <= 25 else 10
            bands = [(6, "poor", "Under 6 h"), (7, "fair", "6 to 7 h"), (9, "good", "7 to 9 h"),
                     (top, "fair", f"9 to {top} h"), (None, "poor", f"Over {top} h")]
        return bands, [NSF], unsure + ["There is no agreed healthy amount of deep or REM sleep, so those are not rated."]
    if key == "resting_hr":
        if estimated:
            return ([(40, "fair", "Under 40"), (60, "good", "40 to 59"), (80, "fair", "60 to 79"), (None, "poor", "80 or more")],
                    [PULSE_RISK, PULSE],
                    ["This is a rough rating. Yours is estimated from the lowest half hour of your sleep, and medical ranges "
                     "are for sitting awake, when the heart beats faster. So under 60 counts as good here, not excellent.",
                     "For a proper one, count your pulse for a minute after sitting quietly for five, and enter it "
                     "under Log, Weight.", "Under 40 is common in endurance athletes. " + SEEK])
        return ([(40, "fair", "Under 40"), (60, "excellent", "40 to 59"), (80, "good", "60 to 79"),
                 (101, "fair", "80 to 100"), (None, "poor", "Over 100")], [PULSE, PULSE_RISK],
                ["60 to 100 is the normal range. Within it, lower is linked to a longer life. Some medicines slow the pulse.",
                 "Under 40 is common in endurance athletes. For anyone else, and for over 100: " + SEEK[0].lower() + SEEK[1:]])
    if key == "spo2":
        return ([(93, "poor", "92% or less"), (95, "fair", "93 to 94%"), (None, "good", "95 to 100%")], [OXYGEN, OXYGEN_SLEEP],
                ["Healthy people are at about 96.5% for most of the night, with short dips to about 90%.", WRIST, "If a finger meter also shows 92% or less, call a doctor. At 88% or less, or if you "
                 "are short of breath, get help right away. Lung disease and altitude lower the normal value."])
    if key == "respiratory_rate":
        return ([(9, "poor", "8 or less"), (12, "fair", "9 to 11"), (21, "good", "12 to 20"), (25, "fair", "21 to 24"),
                 (None, "poor", "25 or more")], [BREATHS, BREATHS_SLEEP],
                ["Asleep, 9 in 10 healthy adults are between 11.8 and 19.2.", "A rise of several breaths above your own usual "
                 "often comes with an infection. " + SEEK])
    if key == "steps":
        low, good, top = (4000, 6000, 8000) if years >= 60 else (5000, 8000, 10000)
        return ([(low, "poor", f"Under {low:,}"), (good, "fair", f"{low:,} to {good:,}"), (top, "good", f"{good:,} to {top:,}"),
                 (None, "excellent", f"{top:,} or more")], [STEPS],
                unsure + [f"The risk of dying early falls with more steps until {good:,} to {top:,} a day at your age, and "
                          "then levels off. The largest gain is at the lower end."])
    if key == "active_min":
        return ([(75, "poor", "Under 75 min"), (150, "fair", "75 to 150 min"), (300, "good", "150 to 300 min"),
                 (None, "excellent", "Over 300 min")], [MOVE],
                ["For moderate exercise. Hard exercise, such as running, counts double, and brisk walking counts too even if "
                 "it is not logged as a workout, so you may do better than this shows.",
                 "Strength training on two or more days a week is advised as well."])
    if key == "vo2_max":
        a, b, c = VO2[who["sex"]][min(max(who["age"] // 10, 2), 7) - 2]
        return ([(a, "poor", f"Under {a}"), (b, "fair", f"{a} to {b}"), (c, "good", f"{b} to {c}"),
                 (None, "excellent", f"{c} or more")], [FITNESS],
                ["Compared with people of your age and sex in the United States: excellent is the top quarter, poor the "
                 "bottom quarter.", "A watch estimates this and can be several points off."])
    if key == "body_fat":
        a, b, c = BODY_FAT[who["sex"]][min(max(who["age"] // 20, 1), 3) - 1]
        return ([(a, "fair", f"Under {a}%, low"), (b, "good", f"{a} to {b}%"), (c, "fair", f"{b} to {c}%, high"),
                 (None, "poor", f"{c}% or more, very high")], [FAT],
                ["For your age and sex. Scales and watches can be several points off, and vary with how much you drank."])
    if key == "weight":
        return ([(17, "poor", "Under 17"), (18.5, "fair", "17 to 18.5, underweight"), (25, "good", "18.5 to 25"),
                 (30, "fair", "25 to 30, overweight"), (None, "poor", "30 or more, obesity")], [BMI],
                ["BMI does not tell muscle from fat. If you train a lot, body fat says more.",
                 "For people of Asian descent, risks begin at a lower BMI."])
    return None


UNRATED = {"hrv": ("There is no accepted healthy range for heart rate variability. It differs widely between healthy people, "
                   "falls with age, and depends on how it is measured. What counts is your own trend: a clear drop below "
                   "your usual often follows poor sleep, alcohol, hard training or an illness.", [HRV])}
PERSONAL = ("vo2_max", "body_fat", "weight")
WHOLE = ("resting_hr", "spo2", "respiratory_rate")  # compared as they are read off, without decimals


def rate(key, value, who, estimated=False):
    """{level, value, ranges, sources, notes}; {missing} if details about the person are needed; None if there is none."""
    links = lambda sources: [{"name": name, "url": url} for name, url in sources]
    if value is None or who and who["age"] < 18:
        return None
    if key in UNRATED:
        return {"level": None, "ranges": [], "notes": [UNRATED[key][0]], "sources": links(UNRATED[key][1])}
    if key in PERSONAL and not who:
        return {"level": None, "missing": True}
    if key == "body_fat" and who["age"] >= 80:
        return None
    found = _ranges(key, who, estimated)
    if not found:
        return None
    bands, sources, notes = found
    out = {}
    if key == "weight":
        value = out["bmi"] = value / (who["height"] / 100) ** 2
    if key in WHOLE:
        value = int(value + .5)
    here = next(i for i, b in enumerate(bands) if b[0] is None or value < b[0])
    return {**out, "level": bands[here][1], "here": here, "ranges": [{"level": b[1], "label": b[2]} for b in bands],
            "sources": links(sources), "notes": notes}


def average(card, days, who):
    """The rating of an average on the trend wall, or None while there is too little to judge by."""
    key, count = card["key"], card["count"]
    if card["weekly"]:
        if len(days) < 7:
            return None
    elif key not in PERSONAL and count < 3:
        return None
    estimated = key == "resting_hr" and any(d.get("resting_hr_estimated") for d in days)
    return rate(key, card["average"], who, estimated)


def of_day(summary, who):
    """Levels for the tiles of one day."""
    out = {}
    for key in ("sleep_h", "resting_hr", "spo2"):
        r = rate(key, summary.get(key), who, summary.get("resting_hr_estimated"))
        if r and r["level"]:
            out[key] = r["level"]
    return out
