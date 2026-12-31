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

## Habit reminders

Under Habits, add or edit a habit and choose **Remind me**: at set times (one or more a day) or at intervals between
two times. The HealthDash app for Android shows the reminders, on time and also while it is closed or offline.

- They come only on the days of the habit, and stop for the day once it is done. A habit with a number of times a week
  is reminded of every day until that number is reached. A habit with "at most" as its goal is always reminded of.
- Tick-off habits and habits that follow a workout have a **Done** button on the reminder, small counts **+1**, and water
  **+250 ml**. The app passes this on to HealthDash the next time you open it.
- **Snooze** asks for how long: 15 minutes, 1 hour or 3 hours. Other reminders of that habit wait until then too.
- **Skip today** ends the reminders of that habit for the day. The day does not count as done, so a streak can
  end. If there is one, the reminder then offers to protect it.
- The app learns of changes made elsewhere, in a browser or by your watch, only when it is opened.
- If reminders stay away, open Android's settings for HealthDash, and set battery use to Unrestricted.

## Protecting a streak

When a day without a habit would end its streak, Today shows **Protect my streak** under the habit. The streak then goes
on as if the day had not been planned. Tap again to take it back.

- It works twice in a calendar month for each habit. A protected day on which you do the habit after all is not used up.
- For a day you missed earlier, open that day first. After several missed days, start with the oldest.
- For a habit with a number of times a week, a protected day stands in for one of those times.

## Ratings

Trends and Today rate some measurements against published ranges for healthy adults. Under Trends the average of the
chosen period is rated, once there are at least three days of data; on Today it is that one day, which says less. Open a
measurement to see its ranges and their sources.

- **Excellent** is used only where the evidence says that better than normal is healthier: resting heart rate, VO₂ max,
  steps and exercise. For sleep, blood oxygen, breathing, weight and body fat, Good is the best there is.
- **Fair** is just outside the healthy range, or below average. **Poor** is well outside it.
- A resting heart rate estimated from sleep gets a rough rating, because medical ranges are for sitting awake.
- Heart rate variability and the stages of sleep are not rated: there is no accepted healthy range.
- Weight, body fat and VO₂ max need your date of birth, sex and height, under Nutrition. There are no ratings under 18.

The lines between the ratings are partly HealthDash's own choice where a study gives none. It is a guide, not a diagnosis.

## Nutrition

The BMR calculator uses the Mifflin-St Jeor formula, or Katch-McArdle if you know your body fat. BMR times an activity
factor gives your maintenance calories. The daily target adds or removes 1100 kcal for each kilogram a week, never
goes below 1200 kcal (women) or 1500 kcal (men) unless your maintenance is lower, and does not plan more than 1% of
your weight a week. It is an estimate for healthy adults, not medical advice.

The macro builder starts from that target. Protein is set per kilogram of body weight, fat as a share of the
calories, and carbs take the rest. **Use as my daily goals** saves the result.

## Samsung Health

Samsung has no web service that a server can read. The HealthDash app on your Android phone brings the data instead:

Galaxy Watch → Samsung Health → Health Connect (part of Android) → HealthDash app → HealthDash

1. Connect the app under Settings → Phone app.
2. In Samsung Health: Settings → Health Connect, and allow all data.
3. In the HealthDash app: Settings → Health Connect → Turn on, and allow all data.

Good to know:

- The first time it reads the last 30 days. For everything before, see below. After that it sends what is new
  whenever the app is open. It does not read while the app is closed; the next time you open it, it catches up.
- The address works on your home network. To sync away from home, use Tailscale on the phone and enter Home
  Assistant's Tailscale address, with the port, in the app: tap your initial, then Change address.
- If you change the port in Home Assistant, new codes use it. In a phone that is already connected, use Change address.
- The connection is plain HTTP. Do not forward the port on your router. Through it, only phones you connected can read
  or add anything.
- Samsung Health does not share its resting heart rate. HealthDash estimates it: the lowest steady half hour of heart rate
  while you slept. It needs a recorded night with at least three hours of heart rate, and can differ from Samsung's number
  by a few beats. A value from another app, or one you enter yourself, is used instead.
- The app only reads, with one exception that you turn on yourself: Settings → Health Connect → Send water adds the
  water you log in HealthDash to Health Connect, and follows when you change or delete it. Samsung Health does not read water
  from there (December 2026), but other apps do. Turning it off leaves what was already sent.
- Cycle and sexual health data is never read.

### Older data

The app reads only recent data from Health Connect. Samsung Health's own export goes back further:

1. In Samsung Health on the phone: Settings → Download personal data. It saves a folder or a ZIP file on the phone, usually
   under Download → Samsung Health.
2. Copy it to your computer, for example over USB or with Quick Share.
3. Open HealthDash there, go to Settings → Samsung Health → Older data, and choose the ZIP file or the folder.

It imports steps, distance, floors, calories, sleep, heart rate, heart rate variability, blood oxygen, respiratory rate,
skin temperature, weight, body fat, workouts, water and food. Anything else in the export is ignored, and the file is
deleted once it is read.

You can import a newer export later: it updates what is there. Remove import takes out everything that came from exports
and keeps what Health Connect sent. Samsung does not document the export, so if something is missing, the message after
the import and HealthDash's log say what was not understood.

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
