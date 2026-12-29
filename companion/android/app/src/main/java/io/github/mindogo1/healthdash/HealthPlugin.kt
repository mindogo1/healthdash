package io.github.mindogo1.healthdash

import android.content.Intent
import androidx.activity.result.ActivityResultLauncher
import androidx.health.connect.client.HealthConnectClient
import androidx.health.connect.client.HealthConnectFeatures
import androidx.health.connect.client.PermissionController
import androidx.health.connect.client.changes.DeletionChange
import androidx.health.connect.client.permission.HealthPermission
import androidx.health.connect.client.records.*
import androidx.health.connect.client.request.ChangesTokenRequest
import com.getcapacitor.JSArray
import com.getcapacitor.JSObject
import com.getcapacitor.Plugin
import com.getcapacitor.PluginCall
import com.getcapacitor.PluginMethod
import com.getcapacitor.annotation.CapacitorPlugin
import java.time.Instant
import java.time.LocalDate
import java.time.ZoneId
import kotlin.reflect.KClass
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.launch
import org.json.JSONArray
import org.json.JSONObject

/**
 * Reads Health Connect, where Samsung Health puts its data, and adds the water logged in HealthDash if asked to. Only while
 * the app is open.
 */
@CapacitorPlugin(name = "Health")
class HealthPlugin : Plugin() {
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Default)
    private val zone: ZoneId get() = ZoneId.systemDefault()
    private lateinit var ask: ActivityResultLauncher<Set<String>>
    private var asking: PluginCall? = null

    private val types: Map<String, KClass<out Record>> = mapOf(
        "steps" to StepsRecord::class, "distance" to DistanceRecord::class,
        "active_calories" to ActiveCaloriesBurnedRecord::class, "total_calories" to TotalCaloriesBurnedRecord::class,
        "heart_rate" to HeartRateRecord::class, "resting_heart_rate" to RestingHeartRateRecord::class,
        "heart_rate_variability" to HeartRateVariabilityRmssdRecord::class,
        "oxygen_saturation" to OxygenSaturationRecord::class, "respiratory_rate" to RespiratoryRateRecord::class,
        "weight" to WeightRecord::class, "body_fat" to BodyFatRecord::class, "lean_body_mass" to LeanBodyMassRecord::class,
        "vo2_max" to Vo2MaxRecord::class, "skin_temperature" to SkinTemperatureRecord::class,
        "sleep" to SleepSessionRecord::class, "exercise" to ExerciseSessionRecord::class,
        "hydration" to HydrationRecord::class, "nutrition" to NutritionRecord::class,
    )

    private val writeWater = HealthPermission.getWritePermission(HydrationRecord::class)

    override fun load() {
        ask = bridge.registerForActivityResult(PermissionController.createRequestPermissionResultContract()) { _ ->
            asking?.let { reply(it) }
            asking = null
        }
    }

    override fun handleOnDestroy() = scope.cancel()

    private fun state() = when (HealthConnectClient.getSdkStatus(context)) {
        HealthConnectClient.SDK_AVAILABLE -> "ready"
        HealthConnectClient.SDK_UNAVAILABLE_PROVIDER_UPDATE_REQUIRED -> "install"
        else -> "missing"
    }

    private fun client() = HealthConnectClient.getOrCreate(context)

    private fun wanted(client: HealthConnectClient) = types.filterKeys {
        it != "skin_temperature" || client.features.getFeatureStatus(HealthConnectFeatures.FEATURE_SKIN_TEMPERATURE) ==
            HealthConnectFeatures.FEATURE_STATUS_AVAILABLE
    }

    private suspend fun allowed(client: HealthConnectClient): Map<String, KClass<out Record>> {
        val granted = client.permissionController.getGrantedPermissions()
        return wanted(client).filterValues { HealthPermission.getReadPermission(it) in granted }
    }

    private fun run(call: PluginCall, work: suspend () -> JSObject) {
        scope.launch {
            try { call.resolve(work()) } catch (e: CancellationException) { throw e } catch (e: Exception) {
                call.reject(e.message ?: e.javaClass.simpleName)
            }
        }
    }

    private fun reply(call: PluginCall) = run(call) {
        val out = JSObject().put("state", state())
        if (state() == "ready") client().let { out.put("allowed", JSArray(allowed(it).keys)).put("wanted", wanted(it).size)
            .put("water", writeWater in it.permissionController.getGrantedPermissions()) }
        out
    }

    @PluginMethod
    fun status(call: PluginCall) = reply(call)

    @PluginMethod
    fun allow(call: PluginCall) = ask(call) { wanted(client()).values.map { HealthPermission.getReadPermission(it) }.toSet() }

    @PluginMethod
    fun allowWater(call: PluginCall) = ask(call) { setOf(writeWater, HealthPermission.getReadPermission(HydrationRecord::class)) }

    private fun ask(call: PluginCall, wanted: () -> Set<String>) {
        if (state() != "ready") return reply(call)
        val permissions = wanted()
        activity.runOnUiThread {
            asking?.reject("Asked again.")
            asking = call
            try { ask.launch(permissions) } catch (e: Exception) { asking = null; call.reject(e.message) }
        }
    }

    /** Android's own page, for when it no longer shows the question. Before Android 14 also where to install it. */
    @PluginMethod
    fun manage(call: PluginCall) {
        val intent = if (state() == "install") Intent(Intent.ACTION_VIEW,
            android.net.Uri.parse("market://details?id=com.google.android.apps.healthdata&url=healthconnect%3A%2F%2Fonboarding"))
        else HealthConnectClient.getHealthConnectManageDataIntent(context)
        try { activity.startActivity(intent); call.resolve() } catch (e: Exception) { call.reject("Could not open Health Connect.") }
    }

    /** days: how many calendar days back, today included. changes: what the last read returned, to learn of deletions. */
    @PluginMethod
    fun read(call: PluginCall) = run(call) {
        val client = client()
        val may = allowed(client)
        val first = LocalDate.now(zone).minusDays((call.getInt("days") ?: 1) - 1L)
        // Asked for before reading, so that nothing deleted in between is missed.
        val next = if (may.isEmpty()) null else client.getChangesToken(ChangesTokenRequest(may.values.toSet()))
        val data = HealthReader(client, may.keys, first, Instant.now(), zone, context.packageName).all()
        if (may.isNotEmpty()) call.getString("changes")?.let { data.put("deleted", deleted(client, it)) }
        JSObject().put("data", data).put("changes", next)
    }

    /** from: the first day, drinks: [{id, at (milliseconds), ml}], all that were logged in HealthDash since then. */
    @PluginMethod
    fun writeWater(call: PluginCall) = run(call) {
        val list = call.getArray("drinks")
        val drinks = (0 until list.length()).map { list.getJSONObject(it) }
            .map { Drink(it.getString("id"), Instant.ofEpochMilli(it.getLong("at")), it.getDouble("ml")) }
        val from = LocalDate.parse(call.getString("from")).atStartOfDay(zone).toInstant()
        val (written, deleted) = writeWater(client(), context.packageName, drinks, from, Instant.now(), zone)
        JSObject().put("written", written).put("deleted", deleted)
    }

    private suspend fun deleted(client: HealthConnectClient, since: String): JSONArray {
        val out = JSONArray()
        var token = since
        try {
            while (true) {
                val page = client.getChanges(token)
                if (page.changesTokenExpired) break
                page.changes.forEach { if (it is DeletionChange) out.put(JSONObject().put("id", it.recordId)) }
                if (!page.hasMore) break
                token = page.nextChangesToken
            }
        } catch (e: SecurityException) { /* a permission was withdrawn since */ }
        return out
    }
}
