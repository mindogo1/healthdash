package io.github.mindogo1.healthdash

import android.app.AlarmManager
import android.app.Application
import android.app.NotificationManager
import android.content.Context
import android.content.Intent
import java.time.Instant
import java.time.LocalDate
import java.time.LocalTime
import java.time.ZoneId
import org.json.JSONArray
import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.RuntimeEnvironment
import org.robolectric.Shadows.shadowOf
import org.robolectric.annotation.Config

@RunWith(RobolectricTestRunner::class)
@Config(sdk = [35], application = Application::class)
class RemindersTest {
    private val zone = ZoneId.of("Europe/Vilnius")
    private fun json(id: Int, vararg at: Int, days: Int = 127, until: String? = null, tap: String? = "check") =
        JSONObject().put("id", id).put("title", "Habit $id").put("text", "Now").put("days", days).put("at", JSONArray(at.toList()))
            .put("until", until ?: JSONObject.NULL).put("tap", tap ?: JSONObject.NULL).put("button", if (tap == null) JSONObject.NULL else "Done")
    private fun at(day: String, time: String) = LocalDate.parse(day).atTime(LocalTime.parse(time)).atZone(zone).toInstant()

    @Test
    fun findsTheNext() {
        val both = listOf(Rule(json(1, 480, 1200)), Rule(json(2, 540, days = 1))) // the second on Mondays only
        fun next(day: String, time: String) = both.next(at(day, time), zone)?.let { it.first to it.second.id }
        assertEquals(at("2026-12-29", "20:00") to 1, next("2026-12-29", "08:00"))
        assertEquals(at("2026-12-30", "08:00") to 1, next("2026-12-29", "20:00"))
        assertEquals(at("2027-01-04", "09:00") to 2, next("2027-01-04", "08:00"))
        val done = listOf(Rule(json(1, 480, days = 64, until = "2027-01-03"))) // Sundays, done until this one
        assertEquals(at("2027-01-10", "08:00"), done.next(at("2026-12-29", "12:00"), zone)?.first)
        assertNull(emptyList<Rule>().next(at("2026-12-29", "12:00"), zone))
        // The clock goes forward at 03:00 on March 28: a reminder at 03:30 still comes, once.
        assertEquals(at("2027-03-28", "04:30"), listOf(Rule(json(1, 210))).next(at("2027-03-28", "02:00"), zone)?.first)
    }

    @Test
    fun findsWhatIsDue() {
        val rules = listOf(Rule(json(1, 480, 490)), Rule(json(2, 1439)), Rule(json(3, 480, until = "2026-12-29")))
        fun due(from: Instant, to: Instant) = rules.due(from, to, zone).map { it.first.id to it.second.toString() }
        assertEquals(listOf(1 to "2026-12-29"), due(at("2026-12-29", "07:59"), at("2026-12-29", "08:30")))
        assertEquals(emptyList<Any>(), due(at("2026-12-29", "08:10"), at("2026-12-29", "08:30")))
        assertEquals(listOf(2 to "2026-12-29"), due(at("2026-12-29", "23:30"), at("2026-12-30", "00:10"))) // just after midnight
        assertEquals(emptyList<Any>(), due(at("2026-12-29", "09:00"), at("2026-12-29", "08:00"))) // the clock was set back
    }

    @Test
    fun putsOffAndSkips() {
        val day = LocalDate.parse("2026-12-29")
        fun rule(until: Instant, vararg times: Int, done: Set<LocalDate> = emptySet()) = listOf(Rule(json(1, *times), done, Snooze(day, until)))
        fun due(r: List<Rule>, from: Instant, to: Instant) = r.due(from, to, zone).map { it.second.toString() }
        // 08:00 put off for three hours: 09:00 and 10:00 wait too, 12:00 comes as ever.
        val hourly = rule(at("2026-12-29", "11:00"), 480, 540, 600, 720)
        assertEquals(at("2026-12-29", "11:00"), hourly.next(at("2026-12-29", "08:01"), zone)?.first)
        assertEquals(at("2026-12-29", "12:00"), hourly.next(at("2026-12-29", "11:00"), zone)?.first)
        assertEquals(emptyList<Any>(), due(hourly, at("2026-12-29", "08:01"), at("2026-12-29", "10:30")))
        assertEquals(listOf("2026-12-29"), due(hourly, at("2026-12-29", "10:30"), at("2026-12-29", "11:00")))
        // Past midnight it is still about the day before.
        val late = rule(at("2026-12-30", "00:30"), 1410)
        assertEquals(at("2026-12-30", "00:30"), late.next(at("2026-12-30", "00:10"), zone)?.first)
        assertEquals(listOf("2026-12-29"), due(late, at("2026-12-30", "00:10"), at("2026-12-30", "00:31")))
        // Done in the meantime.
        val done = rule(at("2026-12-29", "11:00"), 480, 720, done = setOf(day))
        assertEquals(emptyList<Any>(), due(done, at("2026-12-29", "10:30"), at("2026-12-29", "12:30")))
        assertEquals(at("2026-12-30", "08:00"), done.next(at("2026-12-29", "08:01"), zone)?.first)
    }

    @Test
    fun buttonsPutOffAndSkip() {
        val c: Context = RuntimeEnvironment.getApplication()
        val alarms = shadowOf(c.getSystemService(AlarmManager::class.java))
        val shown = shadowOf(c.getSystemService(NotificationManager::class.java))
        val always = (0..1439).toList().toIntArray()
        fun press(id: Int, label: String) =
            ReminderReceiver().onReceive(c, shadowOf(shown.getNotification(id).actions.single { it.title == label }.actionIntent).savedIntent)
        fun fire() {
            c.getSharedPreferences("reminders", 0).edit().putLong("last", System.currentTimeMillis() - 120_000).commit()
            ReminderReceiver().onReceive(c, Intent(Reminders.DUE))
        }
        val rules = JSONArray().put(json(7, *always)).put(json(8, *always))
        Reminders.set(c, rules)
        fire()
        press(7, "Snooze")
        assertEquals(listOf("15 min", "1 hour", "3 hours"), shown.getNotification(7).actions.map { it.title })
        press(7, "1 hour")
        assertNull(shown.getNotification(7))
        press(8, "Skip today")
        assertNull(shown.getNotification(8))
        val left = alarms.scheduledAlarms.single().triggerAtMs - System.currentTimeMillis()
        assertTrue("$left", left in 3_590_000..3_600_000) // nothing earlier: 7 is put off, 8 skipped
        fire()
        assertEquals(0, shown.size())
        assertEquals(0, Reminders.taps(c).length()) // neither is a change to the habit
        // As if the hour had passed: it is back, with its own buttons, and opening the app does not take it away.
        val prefs = c.getSharedPreferences("reminders", 0)
        prefs.edit().putString("snoozes", prefs.getString("snoozes", "")!!.replace(Regex("\"until\":\\d+"), "\"until\":${System.currentTimeMillis() - 1000}")).commit()
        fire()
        Reminders.set(c, rules)
        assertEquals(listOf("Done", "Snooze", "Skip today"), shown.getNotification(7).actions.map { it.title })
        assertNull(shown.getNotification(8))
        Reminders.forget(c, null)
        fire()
        assertEquals(2, shown.size())
    }

    @Test
    fun skippingAsksToProtectTheStreak() {
        val c: Context = RuntimeEnvironment.getApplication()
        val shown = shadowOf(c.getSystemService(NotificationManager::class.java))
        val today = LocalDate.now().toString()
        fun set(month: String, left: Int) = Reminders.set(c, JSONArray().put(json(7, 480).put("protect", JSONObject().put("month", month).put("left", left))))
        fun buttons() = shown.getNotification(7)?.actions?.map { it.title }
        set(today.take(7), 1)
        Reminders.skip(c, 7, today)
        assertEquals(listOf("Protect my streak"), buttons())
        ReminderReceiver().onReceive(c, shadowOf(shown.getNotification(7).actions[0].actionIntent).savedIntent)
        assertNull(shown.getNotification(7))
        assertEquals("protect", Reminders.taps(c).getJSONObject(0).getString("tap"))
        Reminders.skip(c, 7, today)
        assertNull(buttons()) // that was the last one
        set("2020-01", 0) // the app was last open in another month
        Reminders.skip(c, 7, today)
        assertEquals(listOf("Protect my streak"), buttons())
        Reminders.set(c, JSONArray().put(json(7, 480)))
        Reminders.skip(c, 7, today)
        assertNull(buttons()) // no streak to protect
    }

    @Test
    fun remindsAndTakesTheTap() {
        val c: Context = RuntimeEnvironment.getApplication()
        val alarms = shadowOf(c.getSystemService(AlarmManager::class.java))
        val shown = shadowOf(c.getSystemService(NotificationManager::class.java))
        val today = LocalDate.now().toString()
        fun send(action: String) = ReminderReceiver().onReceive(c, Intent(action))
        Reminders.set(c, JSONArray().put(json(7, *(0..1439).toList().toIntArray())).put(json(8, *(0..1439).toList().toIntArray(), tap = null)))
        assertEquals(1, alarms.scheduledAlarms.size)
        assertEquals(Reminders.next(c)!!.first.toEpochMilli(), alarms.scheduledAlarms[0].triggerAtMs)
        send(Reminders.DUE)
        assertEquals(0, shown.size()) // too early
        // As if the alarm had been set two minutes ago.
        c.getSharedPreferences("reminders", 0).edit().putLong("last", System.currentTimeMillis() - 120_000).commit()
        send(Intent.ACTION_BOOT_COMPLETED)
        assertEquals(2, shown.size())
        assertEquals("Habit 7", shadowOf(shown.getNotification(7)).contentTitle)
        assertEquals(listOf("Snooze", "Skip today"), shown.getNotification(8).actions.map { it.title })
        assertEquals(listOf("Done", "Snooze", "Skip today"), shown.getNotification(7).actions.map { it.title })
        val button = shown.getNotification(7).actions[0]
        ReminderReceiver().onReceive(c, shadowOf(button.actionIntent).savedIntent)
        assertNull(shown.getNotification(7))
        val tap = Reminders.taps(c).getJSONObject(0)
        assertEquals(listOf(7, "check", today), listOf(tap.getInt("id"), tap.getString("tap"), tap.getString("date")))
        c.getSharedPreferences("reminders", 0).edit().putLong("last", System.currentTimeMillis() - 120_000).commit()
        send(Reminders.DUE)
        assertNull(shown.getNotification(7)) // ticked off, so silent for today
        assertEquals(1, alarms.scheduledAlarms.size)
        Reminders.forget(c, tap.getLong("at"))
        assertEquals(0, Reminders.taps(c).length())
        Reminders.set(c, JSONArray())
        assertEquals(0, shown.size())
        assertEquals(0, alarms.scheduledAlarms.size)
    }
}
