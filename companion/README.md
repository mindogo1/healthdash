# HealthDash for Android and iPhone

The same pages as in the browser, plus an offline mode:

- The phone keeps a copy of the last 30 days, your habits, goals and trends.
- What you log, edit or delete without a connection stays on the phone and is sent later, once, with the time you made it.
- It syncs when you open the app, when the connection returns, after every entry, and every minute while it is open.
  It does not sync while it is closed.
- If something was changed in two places, the newest change is kept. An entry deleted in HealthDash stays deleted.
- Goals, new habits and other settings need a connection.

On Android it can also read Health Connect, where Samsung Health and other apps share their data: turn it on in the app
under Settings. It does this only while the app is open, reads and never changes what other apps wrote, and sends
the data only to your own HealthDash. If you turn it on, it also adds the water you log in HealthDash to Health Connect.

On Android it also shows the reminders of your habits, even while it is closed.

It needs HealthDash 2.2.0 or newer, and 2.6.0 for reminders.

## Connect it

1. In HealthDash in a browser: Settings → Phone app → Connect a phone.
2. Scan the code with the phone's camera and tap **Open in the HealthDash app**. Or open the app and enter the address
   and code.

The phone has to reach port 8098 (or the one you set) of the machine that runs HealthDash: on your home network, or from anywhere through a
VPN such as Tailscale. Do not forward the port on your router, because the connection is plain HTTP.

Lost the phone? Disconnect it in the same place in Settings.

## Install it

**Android**: on the phone, download
[healthdash.apk](https://github.com/mindogo1/healthdash/raw/main/companion/healthdash.apk) (version 1.10.0), open it and
allow installing from that source. Builds of the newest code are under Actions → Companion app → a run → Artifacts
(sign in to download), but those are signed with another key.

Android only updates an app that was signed with the same key. Without your own key every build is signed differently,
and you have to uninstall the old one first: sync before you do. To use your own key, create it once and keep it safe:

```bash
keytool -genkeypair -keystore healthdash.jks -alias healthdash -keyalg RSA -keysize 4096 -validity 10000 -dname CN=HealthDash
```

Then add two repository secrets on GitHub: `HEALTHDASH_KEYSTORE_BASE64` (the output of `base64 -w0 healthdash.jks`) and
`HEALTHDASH_KEYSTORE_PASSWORD`. Never commit the key.

**iPhone**: Apple does not allow installing an app file directly. Either

- open `ios/App/App.xcodeproj` in Xcode 27 on a Mac, choose your Apple account as the team, and run it on the phone, or
- sign `healthdash-unsigned.ipa` from the same Actions page with a tool such as Sideloadly or AltStore.

With a free Apple account the app stops opening after 7 days and has to be installed again; with a paid developer
account it lasts a year. Installing it again over the old one keeps its data.

## Build it

Needs Node 24, and for Android Java 21 and the Android SDK.

```bash
npm ci
npm test
npm run sync
cd android && ./gradlew assembleRelease
```

`src/offline.js` is the sync, `src/health.js` and `HealthReader.kt` read Health Connect, `src/native.js` the phone's side, `src/main.js` what the app adds to the pages from
`healthdash/app/static`. Raise the version in `package.json`.
