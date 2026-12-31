package io.github.mindogo1.healthdash

import android.Manifest
import android.annotation.SuppressLint
import android.app.AlarmManager
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.net.Uri
import android.os.Build
import android.provider.Settings
import androidx.core.app.NotificationCompat
import androidx.core.app.NotificationManagerCompat
import androidx.core.content.edit
import com.getcapacitor.JSArray
import com.getcapacitor.JSObject
import com.getcapacitor.Plugin
import com.getcapacitor.PluginCall
import com.getcapacitor.PluginMethod
import com.getcapacitor.annotation.CapacitorPlugin
import com.getcapacitor.annotation.Permission
import com.getcapacitor.annotation.PermissionCallback
import java.time.Instant
import java.time.LocalDate
import java.time.LocalTime
import java.time.ZoneId
import org.json.JSONArray
import org.json.JSONObject

private fun JSONArray.objects() = (0 until length()).map { getJSONObject(it) }

/** A reminder put off until later, and the day it was for: past midnight that is the day before. */
class Snooze(val day: LocalDate, val until: Instant)

private const val PASSES = 2 // a month, like in stats.py

/** The reminders of one habit, as companion/src/remind.js makes them. done: days ticked off or skipped on a reminder. */
class Rule(json: JSONObject, private val done: Set<LocalDate> = emptySet(), snooze: Snooze? = null) {
    val id = json.getInt("id")
    val title: String = json.getString("title")
    val text: String = json.getString("text")
    val tap: String? = if (json.isNull("tap")) null else json.getString("tap")
    val button: String? = if (json.isNull("button")) null else json.getString("button")
    private val days = json.getInt("days")
    private val protect = json.optJSONObject("protect")

    /** How often the streak can still be protected in a month, as far as the app knew when it was last open. */
    fun passes(month: String) = protect?.let { if (it.getString("month") == month) it.getInt("left") else PASSES } ?: 0

    private val at = json.getJSONArray("at").let { a -> (0 until a.length()).map { a.getInt(it) } }
    private val until = if (json.isNull("until")) null else LocalDate.parse(json.getString("until"))

    fun open(day: LocalDate) = days shr (day.dayOfWeek.value - 1) and 1 == 1 && day !in done && (until == null || day > until)

    /** Null once the habit is done after all. */
    val snoozed = snooze?.takeIf { open(it.day) }

    /** While a reminder is put off, the others of the habit wait too. */
    fun on(day: LocalDate, zone: ZoneId): List<Instant> = if (!open(day)) emptyList()
        else at.map { day.atTime(LocalTime.of(it / 60, it % 60)).atZone(zone).toInstant() }.filter { snoozed == null || it > snoozed.until }
}

/** The first reminder after a moment. Two weeks ahead is enough: every rule comes back within one. */
fun List<Rule>.next(after: Instant, zone: ZoneId): Pair<Instant, Rule>? {
    val today = after.atZone(zone).toLocalDate()
    val regular = (0L..14L).firstNotNullOfOrNull { i ->
        flatMap { r -> r.on(today.plusDays(i), zone).filter { it > after }.map { it to r } }.minByOrNull { it.first }
    }
    val snoozed = mapNotNull { r -> r.snoozed?.until?.takeIf { it > after }?.let { it to r } }
    return (snoozed + listOfNotNull(regular)).minByOrNull { it.first }
}

/** What came due after from, up to and including to, with the day it was for. Each habit at most once. */
fun List<Rule>.due(from: Instant, to: Instant, zone: ZoneId): List<Pair<Rule, LocalDate>> {
    if (from >= to) return emptyList()
    val days = generateSequence(to.atZone(zone).toLocalDate()) { it.minusDays(1) }.takeWhile { it >= from.atZone(zone).toLocalDate() }.toList()
    fun Instant.isDue() = this > from && this <= to
    return mapNotNull { r ->
        (days.firstOrNull { d -> r.on(d, zone).any { it.isDue() } } ?: r.snoozed?.takeIf { it.until.isDue() }?.day)?.let { r to it }
    }
}

/** One alarm at a time: when it goes off, what is due is shown and the next is set. Works with the app closed. */
object Reminders {
    const val CHANNEL = "reminders"
    const val DUE = "io.github.mindogo1.healthdash.DUE"
    const val TAP = "io.github.mindogo1.healthdash.TAP"
    private const val LATE_MS = 60 * 60_000L // after the phone was off: older ones are not worth showing any more
    private const val ASK_MS = 30 * 60_000L
    private const val TEST = -1
    private val SNOOZE = listOf(15 to "15 min", 60 to "1 hour", 180 to "3 hours") // Android shows three buttons at most

    private fun store(c: Context) = c.getSharedPreferences("reminders", Context.MODE_PRIVATE)
    private fun flags(extra: Int) = extra or PendingIntent.FLAG_IMMUTABLE
    private fun notifications(c: Context) = NotificationManagerCompat.from(c)

    fun taps(c: Context) = JSONArray(store(c).getString("taps", "[]"))

    private fun rules(c: Context): List<Rule> {
        val ticked = taps(c).objects().filter { it.getString("tap") == "check" } + list(c, "skips")
        val snoozes = list(c, "snoozes")
        return JSONArray(store(c).getString("rules", "[]")).objects().map { r ->
            val id = r.getInt("id")
            Rule(r, ticked.filter { it.getInt("id") == id }.map { LocalDate.parse(it.getString("date")) }.toSet(),
                snoozes.find { it.getInt("id") == id }?.let { Snooze(LocalDate.parse(it.getString("date")), Instant.ofEpochMilli(it.getLong("until"))) })
        }
    }

    // What was put off or skipped stays on the phone. A few days are enough, and one snooze a habit.
    private fun list(c: Context, key: String) = JSONArray(store(c).getString(key, "[]")).objects()
    private fun remember(c: Context, key: String, entry: JSONObject, keep: (JSONObject) -> Boolean) {
        val left = list(c, key).filter { keep(it) && LocalDate.parse(it.getString("date")) >= LocalDate.now().minusDays(2) }
        store(c).edit(commit = true) { putString(key, JSONArray(left + entry).toString()) }
        notifications(c).cancel(entry.getInt("id"))
        schedule(c, Instant.now())
    }

    @Synchronized fun skip(c: Context, id: Int, date: String) {
        remember(c, "skips", JSONObject().put("id", id).put("date", date)) { true }
        val rule = rules(c).find { it.id == id } ?: return
        val month = date.take(7)
        val left = rule.passes(month) - taps(c).objects().count { it.getInt("id") == id && it.getString("tap") == "protect" && it.getString("date").startsWith(month) }
        if (left > 0) post(c, rule, "Skipped. Protect your streak? $left left this month",
            listOf("Protect my streak" to press(c, id, "protect", date)), silent = true, forMs = ASK_MS)
    }

    @Synchronized fun snooze(c: Context, id: Int, date: String, minutes: Int) =
        remember(c, "snoozes", JSONObject().put("id", id).put("date", date).put("until", System.currentTimeMillis() + minutes * 60_000L)) { it.getInt("id") != id }

    /** The same reminder, without a sound, now asking for how long. */
    @Synchronized fun askHowLong(c: Context, id: Int, date: String) {
        val rule = rules(c).find { it.id == id } ?: return notifications(c).cancel(id)
        post(c, rule, "Remind me again in", SNOOZE.map { (minutes, label) -> label to press(c, id, "snooze", date, minutes) }, silent = true)
    }

    fun next(c: Context) = rules(c).next(Instant.now(), ZoneId.systemDefault())

    @Synchronized fun set(c: Context, rules: JSONArray) {
        val before = rules(c).map { it.id }
        store(c).edit(commit = true) { putString("rules", rules.toString()) }
        // Done in the meantime, or no longer wanted.
        val today = LocalDate.now()
        val open = rules(c).filter { it.open(today) || it.snoozed != null }.map { it.id }
        (before - open.toSet()).forEach { notifications(c).cancel(it) }
        schedule(c, Instant.now())
    }

    @Synchronized fun fire(c: Context) {
        val now = Instant.now()
        val from = maxOf(store(c).getLong("last", now.toEpochMilli()), now.toEpochMilli() - LATE_MS)
        rules(c).due(Instant.ofEpochMilli(from), now, ZoneId.systemDefault()).forEach { (rule, day) -> show(c, rule, day) }
        schedule(c, now)
    }

    @Synchronized fun tap(c: Context, id: Int, tap: String, date: String) {
        val all = taps(c)
        val at = maxOf(System.currentTimeMillis(), (all.objects().maxOfOrNull { it.getLong("at") } ?: 0) + 1) // tells them apart
        all.put(JSONObject().put("id", id).put("tap", tap).put("date", date).put("at", at))
        store(c).edit(commit = true) { putString("taps", all.toString()) }
        notifications(c).cancel(id)
        schedule(c, Instant.now())
    }

    @Synchronized fun forget(c: Context, at: Long?) {
        val left = if (at == null) emptyList() else taps(c).objects().filter { it.getLong("at") != at }
        store(c).edit(commit = true) {
            putString("taps", JSONArray(left).toString())
            if (at == null) remove("skips").remove("snoozes") // the phone was disconnected
        }
    }

    private fun schedule(c: Context, now: Instant) {
        store(c).edit(commit = true) { putLong("last", now.toEpochMilli()) }
        val alarms = c.getSystemService(AlarmManager::class.java)
        val intent = PendingIntent.getBroadcast(c, 0, Intent(DUE, null, c, ReminderReceiver::class.java), flags(PendingIntent.FLAG_UPDATE_CURRENT))
        val at = rules(c).next(now, ZoneId.systemDefault())?.first?.toEpochMilli() ?: return alarms.cancel(intent)
        if (Build.VERSION.SDK_INT < 31 || alarms.canScheduleExactAlarms()) alarms.setExactAndAllowWhileIdle(AlarmManager.RTC_WAKEUP, at, intent)
        else alarms.setAndAllowWhileIdle(AlarmManager.RTC_WAKEUP, at, intent)
    }

    private fun channel(c: Context) = c.getSystemService(NotificationManager::class.java)
        .createNotificationChannel(NotificationChannel(CHANNEL, "Habit reminders", NotificationManager.IMPORTANCE_HIGH))

    fun allowed(c: Context): Boolean {
        channel(c)
        return notifications(c).areNotificationsEnabled() &&
            notifications(c).getNotificationChannel(CHANNEL)?.importance != NotificationManager.IMPORTANCE_NONE
    }

    private fun build(c: Context, id: Int, title: String, text: String): NotificationCompat.Builder {
        channel(c)
        val open = PendingIntent.getActivity(c, id, Intent(c, MainActivity::class.java)
            .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK), flags(PendingIntent.FLAG_UPDATE_CURRENT))
        return NotificationCompat.Builder(c, CHANNEL).setSmallIcon(R.drawable.ic_reminder).setColor(0xFF0B7058.toInt())
            .setContentTitle(title).setContentText(text).setContentIntent(open).setAutoCancel(true)
            .setCategory(NotificationCompat.CATEGORY_REMINDER).setPriority(NotificationCompat.PRIORITY_HIGH)
    }

    /** A button. The address keeps those of one reminder apart: Android does not look at the extras. */
    private fun press(c: Context, id: Int, tap: String, date: String, minutes: Int = 0) = PendingIntent.getBroadcast(c, id,
        Intent(TAP, Uri.fromParts("habit", "$id/$tap/$minutes", null), c, ReminderReceiver::class.java)
            .putExtra("id", id).putExtra("tap", tap).putExtra("date", date).putExtra("minutes", minutes), flags(PendingIntent.FLAG_UPDATE_CURRENT))

    private fun show(c: Context, rule: Rule, day: LocalDate) {
        val date = day.toString()
        post(c, rule, rule.text, listOfNotNull(rule.tap?.let { rule.button.orEmpty() to press(c, rule.id, it, date) },
            "Snooze" to press(c, rule.id, "later", date), (if (day == LocalDate.now()) "Skip today" else "Skip") to press(c, rule.id, "skip", date)))
    }

    @SuppressLint("MissingPermission") // without it Android shows nothing; the card in Settings says so
    private fun post(c: Context, rule: Rule, text: String, buttons: List<Pair<String, PendingIntent>>, silent: Boolean = false, forMs: Long = 0) {
        val out = build(c, rule.id, rule.title, text).setOnlyAlertOnce(silent).setTimeoutAfter(forMs)
        for ((label, press) in buttons) out.addAction(0, label, press)
        notifications(c).notify(rule.id, out.build())
    }

    @SuppressLint("MissingPermission")
    fun test(c: Context) = notifications(c).notify(TEST, build(c, TEST, "Test reminder", "Your habit reminders will look like this").build())
}

/** The alarm, the buttons on a reminder, and what makes Android forget or shift alarms: a restart, an update, the clock. */
class ReminderReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        if (intent.action != Reminders.TAP) return Reminders.fire(context)
        val id = intent.getIntExtra("id", 0)
        val date = intent.getStringExtra("date") ?: return
        when (val tap = intent.getStringExtra("tap") ?: return) {
            "later" -> Reminders.askHowLong(context, id, date)
            "snooze" -> Reminders.snooze(context, id, date, intent.getIntExtra("minutes", 15))
            "skip" -> Reminders.skip(context, id, date)
            else -> Reminders.tap(context, id, tap, date)
        }
    }
}

@CapacitorPlugin(name = "Reminders", permissions = [Permission(strings = [Manifest.permission.POST_NOTIFICATIONS], alias = "notify")])
class RemindersPlugin : Plugin() {
    @PluginMethod
    fun set(call: PluginCall) { Reminders.set(context, call.getArray("reminders")); call.resolve() }

    @PluginMethod
    fun taps(call: PluginCall) = call.resolve(JSObject().put("taps", JSArray(Reminders.taps(context).toString())))

    @PluginMethod
    fun forget(call: PluginCall) { Reminders.forget(context, call.getLong("at")); call.resolve() }

    @PluginMethod
    fun status(call: PluginCall) {
        val next = Reminders.next(context)
        call.resolve(JSObject().put("allowed", Reminders.allowed(context)).put("next", next?.first?.toEpochMilli()).put("title", next?.second?.title))
    }

    /** Android shows the question at most twice; after that only its settings help. */
    @PluginMethod
    fun allow(call: PluginCall) {
        if (Build.VERSION.SDK_INT < 33 || Reminders.allowed(context)) status(call) else requestPermissionForAlias("notify", call, "asked")
    }

    @PermissionCallback
    fun asked(call: PluginCall) = status(call)

    @PluginMethod
    fun test(call: PluginCall) { Reminders.test(context); call.resolve() }

    /** Android's page about this app, with both notifications and battery use. */
    @PluginMethod
    fun settings(call: PluginCall) {
        activity.startActivity(Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS, Uri.fromParts("package", context.packageName, null)))
        call.resolve()
    }
}
