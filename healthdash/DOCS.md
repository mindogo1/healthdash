# HealthDash

Open it from the sidebar. Each Home Assistant user gets a private profile with their own data, goals and
connections.

## Samsung Health

Samsung has no web service that a server can read. The data takes this route instead:

Galaxy Watch → Samsung Health → Health Connect (part of Android) → HC Webhook app → HealthDash

1. In Samsung Health: Settings → Health Connect, and allow all data.
2. Install [HC Webhook](https://github.com/mcnaveen/health-connect-webhook), a free open-source app by another
   developer, and grant its Health Connect permissions, including background access.
3. In HealthDash open Settings. In HC Webhook choose Webhooks → Scan QR code and scan the code.
4. Choose an interval such as 30 minutes, save, and tap Sync Now.
5. In Android's settings, exclude HC Webhook from battery optimisation, or syncs will be late.

Good to know:

- The phone looks back 48 hours. If it cannot reach Home Assistant for longer than that, use a manual sync with
  a date range in HC Webhook to fill the gap. The same works for importing older data.
- The address works on your home network. To sync away from home, use Tailscale on the phone and enter Home
  Assistant's Tailscale address (with `:8098`) in Settings.
- The connection is plain HTTP and the address contains a secret token. Do not forward port 8098 on your router.
  The port only accepts data; nothing can be read through it.
- The Test button in HC Webhook sends invented data. HealthDash confirms it and does not store it.
- Cycle and sexual health data is never requested and is ignored if sent.

## Hevy

Needs Hevy Pro. Create an API key at [hevy.com/settings](https://hevy.com/settings?developer) under Developer and
paste it in Settings. All workouts are imported once; after that, changes are picked up every 30 minutes
(adjustable in the app configuration).

Without Hevy Pro, let Hevy write to Health Connect. Workouts then arrive with the Samsung Health data, but
without exercises and sets.

## Home Assistant sensors

Under Settings you can also pick sensors you already have, such as watch steps from the companion app or a smart
scale. They are read every 5 minutes. When several sources report the same steps, the highest total counts, never
the sum. For a scale that several people use, readings too far from your last weight are ignored.

## Backup

The database and your connections, including the Hevy key, are in the app's data folder and are part of Home
Assistant backups. The app stops for a moment while it is being backed up.
