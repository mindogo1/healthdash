# Changelog

## 2.12.0

- Protect my streak: a habit you cannot do on a day keeps its streak. The day does not count as done, but does not end
  the streak either. Twice a month for each habit, on Today, also for a day you missed earlier
- Fixed: Today showed streaks of more than about a month as too short
- On the phone this needs version 1.10.0 of the app, which also offers it after Skip today on a reminder

## 2.11.0

- Automatic habits can be marked as done by hand, for when you forgot to start the workout on your watch: tap the circle
  on Today, also on an earlier day. Tap again to take it back. This does not add a workout
- A habit that follows one kind of workout can track just that you did it, how long, or how many times a day
- Reminders of such a habit have a Done button
- On the phone this needs version 1.8.0 of the app

## 2.10.0

- An automatic habit can follow one kind of workout, such as Stretching, by times or by minutes. Under Follows you find
  every workout you have done at least once, under the name it has in Samsung Health, Hevy or HealthDash
- On the phone this needs version 1.7.0 of the app

## 2.9.0

- Habits with a number, such as steps or water, are shaded by how near you came to the goal: 5,000 of 8,000 steps is
  darker than 1,000, and only a met goal has the full colour. On Today and in the calendar under Habits
- On the phone this needs version 1.6.0 of the app

## 2.8.0

- Tap a tile on Today, such as Sleep or Water, to see its history
- Workouts, food, water and sleep of a day moved from Today to their own tab, Logs, where you add, correct and delete them
- On the phone this needs version 1.5.0 of the app, which also keeps the last 30 days of each history for when there is
  no connection

## 2.7.0

- Sleep, resting heart rate, blood oxygen, breathing rate, weight, body fat, VO₂ max, steps and workout time are rated
  Excellent, Good, Fair or Poor against published ranges, on Today and under Trends. Open one to see the ranges, where
  you are in them, and the sources
- Fill in your date of birth, sex and height under Nutrition for ratings that depend on them
- On the phone this needs version 1.4.0 of the app

## 2.6.0

- Reminders for habits: once a day, several times a day, or at intervals, such as every 2 hours from 09:00 to 21:00.
  Set them when you add or edit a habit
- The app for Android (1.3.0) shows them, also while it is closed, and stops for the day once the habit is done. A
  habit can be ticked off, and 250 ml of water added, on the reminder itself
- Corrected: Samsung Health does not read water from Health Connect, though other apps do

## 2.5.0

- The app for Android (1.2.0) can add the water you log in HealthDash to Health Connect, from where Samsung Health can
  pick it up. Turn it on in the app under Settings, Health Connect
- Water that comes back from Samsung Health that way counts once

## 2.4.1

- Today: choosing a day in the row of days no longer hides the days after it

## 2.4.0

- Resting heart rate, which Samsung Health does not share, is estimated from the heart rate during sleep. A value from
  another app or one you enter comes first
- A habit that follows your data, such as water, starts with your daily goal as its target instead of 1

## 2.3.0

- Older Samsung Health data: import the export of Samsung Health ("Download personal data") in Settings. It brings steps,
  distance, calories, sleep, heart rate, workouts, weight, water, food and more from before Health Connect
- An import can be repeated and removed again, and what Health Connect also sends is not counted twice

## 2.2.0

- Samsung Health without another app: the HealthDash app for Android (1.1.0) reads Health Connect itself. Turn it on in
  the app under Settings. HC Webhook is no longer needed and no longer supported
- The address for phones uses the port you set in Home Assistant, instead of always 8098
- Connecting a phone is now at the top of Settings

## 2.1.1

- Stops cleanly during updates; Home Assistant logged a warning before

## 2.1.0

- New app for Android and iPhone that works without a connection. Log, edit and delete offline; it syncs both ways as
  soon as it reaches HealthDash. Connect it under Settings → Phone app
- If something was changed in two places, the newest change is kept

## 2.0.1

- Corrected the Samsung Health steps: HC Webhook costs money in the Play Store and is free from GitHub

## 2.0.0

- HealthDash now also runs on its own with Docker, without Home Assistant
- Accounts with a password: add people in Settings, and switch person with the round button at the top
- In Home Assistant everything keeps working as before. You can set a password to sign in from elsewhere too
- New Nutrition page with a BMR calculator, a daily calorie target and a macro builder that sets your goals
- Goals for carbs and fat

## 1.1.0

- Trends is now a wall of cards in two sections, Health and Exercise, each compared with the period before
- Every card opens a detail page: day by day with a 7-day average, by day of the week, and month by month
- New: bedtime and wake-up times, running and swimming pace, weight lifted, and weight change per week
- New: "What goes together" shows clear links in your data, such as sleep after workout days

## 1.0.1

- Water entries you logged by hand can be edited
- Undo button after adding water with one tap

## 1.0.0

- First version
