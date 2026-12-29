# HealthDash

A health dashboard and habit tracker that runs as a Home Assistant app (add-on). Your data stays in one
SQLite database on your own machine and is part of Home Assistant backups.

- **Habits** to tick off, count, or have filled in from your data (steps, workouts, sleep, water and more),
  on fixed days or a number of times a week, with streaks and history
- **Workouts, runs and swims** by hand, from Samsung Health and from Hevy, including sets, personal records
  and sets per muscle. A gym session recorded by both the watch and Hevy counts once
- **Steps, sleep, heart rate, weight, water and calories**, with goals
- **Trends** for health and exercise, compared with the period before, with a detail page for each
- **One profile per Home Assistant user**, created the first time each person opens it

## Install

**From GitHub** (the repository must be public): Settings → Apps → App store → ⋮ → Repositories, add
`https://github.com/mindogo1/healthdash`, then install HealthDash.

**As a local app**: copy the inner `healthdash` folder to the `local_apps` network share (called `addons` in
older versions of the Samba app), then App store → ⋮ → Check for updates. It appears under Local apps.

Start it and turn on **Show in sidebar**. Connecting Samsung Health and Hevy is described in
[DOCS.md](healthdash/DOCS.md).

## Development

```bash
cd healthdash
pip install -r requirements.txt pytest
HEALTHDASH_DEV=1 HEALTHDASH_DB=dev.db TZ=Europe/Vilnius python -m app.main   # http://localhost:8099
```

`HEALTHDASH_DEV=1` turns off the sign-in check. Never set it on a real installation. Run the tests from the
repository root with `python -m pytest tests`.

To release, raise `version` in `healthdash/config.yaml` and add a line to `CHANGELOG.md`. Home Assistant offers
the update when the version changes.
