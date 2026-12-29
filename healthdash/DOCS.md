# HealthDash

Open it from the sidebar. Each Home Assistant user gets a private account with their own data, goals and
connections.

## People

The first person to open HealthDash manages the others under Settings → People. Add people there who have no Home
Assistant user; they get a name and a password. The round button at the top of every page switches person, for
example on a shared tablet.

Nobody can open someone else's data in HealthDash, but the person who manages accounts can set a new password for
anyone, and so could sign in as them.

To open HealthDash outside Home Assistant, set a password under Settings → Your account, enter a port for 8099 in the
app's network settings, and go to that port in a browser. The connection is plain HTTP: use it at home only.

## Nutrition

The BMR calculator uses the Mifflin-St Jeor formula, or Katch-McArdle if you know your body fat. BMR times an activity
factor gives your maintenance calories. The daily target adds or removes 1100 kcal for each kilogram a week, never
goes below 1200 kcal (women) or 1500 kcal (men) unless your maintenance is lower, and does not plan more than 1% of
your weight a week. It is an estimate for healthy adults, not medical advice.

The macro builder starts from that target. Protein is set per kilogram of body weight, fat as a share of the
calories, and carbs take the rest. **Use as my daily goals** saves the result.

## Samsung Health

Samsung has no web service that a server can read. The data takes this route instead:

Galaxy Watch → Samsung Health → Health Connect (part of Android) → HC Webhook app → HealthDash

1. In Samsung Health: Settings → Health Connect, and allow all data.
2. Install HC Webhook, an open-source app by another developer, and grant its Health Connect permissions, including
   background access. It is paid in the Play Store and free as an APK from its
   [GitHub releases](https://github.com/mcnaveen/health-connect-webhook/releases), with the same sync features.
   Android asks you to allow installing from your browser. The developer calls the GitHub version a beta; it does
   not update itself unless you add it to [Obtainium](https://github.com/ImranR98/Obtainium).
3. In HealthDash open Settings. In HC Webhook choose Webhooks → Scan QR code and scan the code.
4. Choose an interval such as 30 minutes, save, and tap Sync Now.
5. In Android's settings, exclude HC Webhook from battery optimisation, or syncs will be late.

Good to know:

- The phone looks back 48 hours. If it cannot reach Home Assistant for longer than that, use a manual sync with
  a date range in HC Webhook to fill the gap. The same works for importing older data.
- The address works on your home network. To sync away from home, use Tailscale on the phone and enter Home
  Assistant's Tailscale address (with `:8098`) in Settings.
- The connection is plain HTTP and the address contains a secret token. Do not forward port 8098 on your router.
  Through the port, only phones you connected under Settings → Phone app can read anything.
- The Test button in HC Webhook sends invented data. HealthDash confirms it and does not store it.
- Cycle and sexual health data is never requested and is ignored if sent.

## Hevy

Needs Hevy Pro. Create an API key at [hevy.com/settings](https://hevy.com/settings?developer) under Developer and
paste it in Settings. All workouts are imported once; after that, changes are picked up every 30 minutes
(adjustable in the app configuration).

Without Hevy Pro, let Hevy write to Health Connect. Workouts then arrive with the Samsung Health data, but
without exercises and sets.

## Phone app

The HealthDash app for Android and iPhone works without a connection and syncs both ways when it reaches this server.
Connect it under Settings → Phone app. Installing it is described at
https://github.com/mindogo1/healthdash/tree/main/companion

## Home Assistant sensors

Under Settings you can also pick sensors you already have, such as watch steps from Home Assistant's own phone app or a smart
scale. They are read every 5 minutes. When several sources report the same steps, the highest total counts, never
the sum. For a scale that several people use, readings too far from your last weight are ignored.

## Backup

The database and your connections, including the Hevy key, are in the app's data folder and are part of Home
Assistant backups. The app stops for a moment while it is being backed up.
