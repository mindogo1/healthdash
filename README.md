# HealthDash

A health dashboard and habit tracker that you run yourself. Your data stays in one SQLite database on your own
machine. It runs on its own with Docker, or as an app (add-on) inside Home Assistant.

- **Habits** to tick off, count, or have filled in from your data (steps, workouts, sleep, water and more),
  on fixed days or a number of times a week, with streaks and history
- **Workouts, runs and swims** by hand, from Samsung Health and from Hevy, including sets, personal records
  and sets per muscle. A gym session recorded by both the watch and Hevy counts once
- **Steps, sleep, heart rate, weight, water and calories**, with goals
- **Trends** for health and exercise, compared with the period before, with a detail page for each
- **Nutrition**: a BMR calculator, a daily calorie target, and a macro builder that turns it into goals
- **Separate people**, each with their own account, data, goals and connections
- **An app for Android and iPhone** that works offline and syncs both ways. On Android it also reads Health Connect,
  which is how data from Samsung Health and other apps arrives

## Run it on its own

You need Docker. Save [docker-compose.yml](docker-compose.yml) in an empty folder, set your time zone in it, and run:

```bash
docker compose up -d --build
```

Open `http://<address of that machine>:8099` and create the first account straight away: until then, anyone on your
network could. That account can add other people under Settings.

To update, in the same folder:

```bash
docker compose build --pull --no-cache
```

```bash
docker compose up -d
```

If nobody can sign in any more, set a new password:

```bash
docker exec -it healthdash python -m app.accounts YOUR-NAME
```

The connection is plain HTTP, meant for your home network. To reach it from outside, use a VPN such as Tailscale, or
a reverse proxy with HTTPS. Do not forward the ports on your router. The data is in the `healthdash-data` volume;
stop the container before copying it.

To read sensors from Home Assistant, set `HASS_URL` and `HASS_TOKEN` in the compose file.

## Run it in Home Assistant

Home Assistant signs people in, so no password is needed.

**From GitHub**: Settings → Apps → App store → ⋮ → Repositories, add
`https://github.com/mindogo1/healthdash`, then install HealthDash.

**As a local app**: copy the inner `healthdash` folder to the `local_apps` network share (called `addons` in
older versions of the Samba app), then App store → ⋮ → Check for updates. It appears under Local apps.

Start it and turn on **Show in sidebar**. This installation has its own database, separate from one run with Docker.

## Connections

Connecting Samsung Health and Hevy is described in
[DOCS.md](healthdash/DOCS.md).

## The phone app

The app in [companion](companion) shows the same pages as the browser, and keeps working without a connection. How to
install and connect it is in [companion/README.md](companion/README.md).

## Development

```bash
cd healthdash
pip install -r requirements.txt pytest
HEALTHDASH_DEV=1 HEALTHDASH_DB=dev.db TZ=Europe/Vilnius python -m app.main   # http://localhost:8099
```

`HEALTHDASH_DEV=1` turns off the sign-in check. Never set it on a real installation. Run the tests from the
repository root with `python -m pytest tests`.

To release, raise the version in `healthdash/config.yaml` and `healthdash/Dockerfile`, and add it to `CHANGELOG.md`. Home Assistant offers
the update when the version changes.
