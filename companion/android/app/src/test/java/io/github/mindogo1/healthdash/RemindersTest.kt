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
        assertNull(shown.getNotification(8).actions)
        val button = shown.getNotification(7).actions.single()
        assertEquals("Done", button.title)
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
