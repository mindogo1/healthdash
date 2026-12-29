package io.github.mindogo1.healthdash

import androidx.health.connect.client.HealthConnectClient
import androidx.health.connect.client.aggregate.AggregateMetric
import androidx.health.connect.client.records.*
import androidx.health.connect.client.records.metadata.Metadata
import androidx.health.connect.client.request.AggregateGroupByDurationRequest
import androidx.health.connect.client.request.AggregateGroupByPeriodRequest
import androidx.health.connect.client.request.AggregateRequest
import androidx.health.connect.client.request.ReadRecordsRequest
import androidx.health.connect.client.time.TimeRangeFilter
import java.time.Duration
import java.time.Instant
import java.time.LocalDate
import java.time.Period
import java.time.ZoneId
import java.time.ZoneOffset
import java.time.format.DateTimeFormatter
import java.time.temporal.ChronoUnit
import kotlin.reflect.KClass
import org.json.JSONArray
import org.json.JSONObject

/** Everything since the start of the first day, for the types in may, in the form HealthDash's ingest.py expects. */
class HealthReader(
    private val client: HealthConnectClient, private val may: Set<String>, private val first: LocalDate,
    private val until: Instant, private val zone: ZoneId,
    private val own: String,
) {
    private val from = first.atStartOfDay(zone).toInstant()
    private val range = TimeRangeFilter.between(from, until)
    private val data = JSONObject()

    private fun text(at: Instant, offset: ZoneOffset?): String =
        at.atZone(offset ?: zone).toOffsetDateTime().format(DateTimeFormatter.ISO_OFFSET_DATE_TIME)

    private fun meta(m: Metadata) = JSONObject().put("id", m.id).put("data_origin", m.dataOrigin.packageName)

    private suspend fun <T : Record> records(key: String, type: KClass<T>, convert: suspend (T) -> JSONObject?) {
        if (key !in may) return
        val out = JSONArray()
        var page: String? = null
        do {
            val res = client.readRecords(ReadRecordsRequest(type, range, pageSize = 1000, pageToken = page))
            res.records.forEach { r -> convert(r)?.let { out.put(it) } }
            page = res.pageToken
        } while (!page.isNullOrEmpty())
        data.put(key, out)
    }

    private fun reading(at: Instant, offset: ZoneOffset?, m: Metadata, field: String, value: Double) =
        JSONObject().put("time", text(at, offset)).put(field, value).put("metadata", meta(m))

    /** Health Connect adds these up itself, so that steps counted by both the watch and the phone count once. */
    private suspend fun totals() {
        val metrics = mapOf<String, AggregateMetric<*>>(
            "steps" to StepsRecord.COUNT_TOTAL, "distance" to DistanceRecord.DISTANCE_TOTAL,
            "active_calories" to ActiveCaloriesBurnedRecord.ACTIVE_CALORIES_TOTAL,
            "total_calories" to TotalCaloriesBurnedRecord.ENERGY_TOTAL).filterKeys { it in may }
        if (metrics.isEmpty()) return
        val days = client.aggregateGroupByPeriod(AggregateGroupByPeriodRequest(metrics.values.toSet(),
            TimeRangeFilter.between(first.atStartOfDay(), until.atZone(zone).toLocalDate().plusDays(1).atStartOfDay()), Period.ofDays(1)))
        fun put(key: String, field: String, value: (androidx.health.connect.client.aggregate.AggregationResult) -> Double?) {
            if (key !in metrics) return
            val out = JSONArray()
            for (d in days) {
                val v = value(d.result) ?: continue
                val start = d.startTime.toLocalDate()
                out.put(JSONObject().put(field, v).put("start_time", text(start.atStartOfDay(zone).toInstant(), null))
                    .put("end_time", text(start.plusDays(1).atStartOfDay(zone).toInstant(), null)))
            }
            data.put(key, out)
        }
        put("steps", "count") { it[StepsRecord.COUNT_TOTAL]?.toDouble() }
        put("distance", "meters") { it[DistanceRecord.DISTANCE_TOTAL]?.inMeters }
        put("active_calories", "calories") { it[ActiveCaloriesBurnedRecord.ACTIVE_CALORIES_TOTAL]?.inKilocalories }
        put("total_calories", "calories") { it[TotalCaloriesBurnedRecord.ENERGY_TOTAL]?.inKilocalories }
    }

    /** A watch measures up to every second. A quarter of an hour is as fine as HealthDash needs it. */
    private suspend fun heartRate() {
        if ("heart_rate" !in may) return
        val out = JSONArray()
        var start = from
        while (start < until) { // in parts: Health Connect limits how many slices one answer may have
            val end = minOf(start.plus(7, ChronoUnit.DAYS), until)
            client.aggregateGroupByDuration(AggregateGroupByDurationRequest(
                setOf(HeartRateRecord.BPM_AVG, HeartRateRecord.BPM_MIN, HeartRateRecord.BPM_MAX),
                TimeRangeFilter.between(start, end), Duration.ofMinutes(15))).forEach { b ->
                val avg = b.result[HeartRateRecord.BPM_AVG] ?: return@forEach
                out.put(JSONObject().put("time", text(b.startTime, null)).put("bpm", avg).put("avg", avg)
                    .put("min", b.result[HeartRateRecord.BPM_MIN]).put("max", b.result[HeartRateRecord.BPM_MAX]))
            }
            start = end
        }
        data.put("heart_rate", out)
    }

    private suspend fun workout(r: ExerciseSessionRecord): JSONObject {
        val out = JSONObject().put("type", r.exerciseType).put("start_time", text(r.startTime, r.startZoneOffset))
            .put("duration_seconds", Duration.between(r.startTime, r.endTime).seconds).put("metadata", meta(r.metadata))
        r.title?.let { out.put("title", it) }
        val metrics = buildSet<AggregateMetric<*>> {
            if ("distance" in may) add(DistanceRecord.DISTANCE_TOTAL)
            if ("steps" in may) add(StepsRecord.COUNT_TOTAL)
            if ("heart_rate" in may) { add(HeartRateRecord.BPM_AVG); add(HeartRateRecord.BPM_MAX) }
        }
        if (metrics.isEmpty() || r.endTime <= r.startTime) return out
        val sum = client.aggregate(AggregateRequest(metrics, TimeRangeFilter.between(r.startTime, r.endTime)))
        sum[DistanceRecord.DISTANCE_TOTAL]?.let { out.put("distance_meters", it.inMeters) }
        sum[StepsRecord.COUNT_TOTAL]?.let { out.put("steps", it) }
        sum[HeartRateRecord.BPM_AVG]?.let { out.put("avg_heart_rate_bpm", it) }
        sum[HeartRateRecord.BPM_MAX]?.let { out.put("max_heart_rate_bpm", it) }
        return out
    }

    suspend fun all(): JSONObject {
        totals()
        heartRate()
        records("resting_heart_rate", RestingHeartRateRecord::class) { reading(it.time, it.zoneOffset, it.metadata, "bpm", it.beatsPerMinute.toDouble()) }
        records("heart_rate_variability", HeartRateVariabilityRmssdRecord::class) { reading(it.time, it.zoneOffset, it.metadata, "rmssd_millis", it.heartRateVariabilityMillis) }
        records("oxygen_saturation", OxygenSaturationRecord::class) { reading(it.time, it.zoneOffset, it.metadata, "percentage", it.percentage.value) }
        records("respiratory_rate", RespiratoryRateRecord::class) { reading(it.time, it.zoneOffset, it.metadata, "rate", it.rate) }
        records("weight", WeightRecord::class) { reading(it.time, it.zoneOffset, it.metadata, "kilograms", it.weight.inKilograms) }
        records("body_fat", BodyFatRecord::class) { reading(it.time, it.zoneOffset, it.metadata, "percentage", it.percentage.value) }
        records("lean_body_mass", LeanBodyMassRecord::class) { reading(it.time, it.zoneOffset, it.metadata, "kilograms", it.mass.inKilograms) }
        records("vo2_max", Vo2MaxRecord::class) { reading(it.time, it.zoneOffset, it.metadata, "ml_per_kg_per_min", it.vo2MillilitersPerMinuteKilogram) }
        records("skin_temperature", SkinTemperatureRecord::class) { r ->
            val d = r.deltas.map { it.delta.inCelsius }
            if (d.isEmpty()) null else reading(r.startTime, r.startZoneOffset, r.metadata, "delta_celsius", d.average())
        }
        records("sleep", SleepSessionRecord::class) { r ->
            val stages = JSONArray()
            r.stages.forEach { stages.put(JSONObject().put("stage", it.stage).put("duration_seconds", Duration.between(it.startTime, it.endTime).seconds)) }
            JSONObject().put("session_end_time", text(r.endTime, r.endZoneOffset)).put("stages", stages)
                .put("duration_seconds", Duration.between(r.startTime, r.endTime).seconds).put("metadata", meta(r.metadata))
        }
        records("exercise", ExerciseSessionRecord::class) { workout(it) }
        // What this app wrote is in HealthDash already.
        records("hydration", HydrationRecord::class) { if (it.metadata.dataOrigin.packageName == own) null else JSONObject().put("start_time", text(it.startTime, it.startZoneOffset)).put("liters", it.volume.inLiters).put("metadata", meta(it.metadata)) }
        records("nutrition", NutritionRecord::class) { r ->
            val out = JSONObject().put("start_time", text(r.startTime, r.startZoneOffset)).put("metadata", meta(r.metadata))
                .put("meal_type", when (r.mealType) { 1 -> "breakfast"; 2 -> "lunch"; 3 -> "dinner"; else -> "snack" })
            r.name?.let { out.put("name", it) }
            r.energy?.let { out.put("calories", it.inKilocalories) }
            r.protein?.let { out.put("protein_grams", it.inGrams) }
            r.totalCarbohydrate?.let { out.put("carbs_grams", it.inGrams) }
            r.totalFat?.let { out.put("fat_grams", it.inGrams) }
            out
        }
        return data.put("timezone", zone.id)
    }
}
