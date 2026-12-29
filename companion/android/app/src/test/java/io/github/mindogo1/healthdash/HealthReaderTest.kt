package io.github.mindogo1.healthdash

import androidx.health.connect.client.aggregate.AggregationResultGroupedByDuration
import androidx.health.connect.client.aggregate.AggregationResultGroupedByPeriod
import androidx.health.connect.client.records.*
import androidx.health.connect.client.records.metadata.Metadata
import androidx.health.connect.client.testing.AggregationResult
import androidx.health.connect.client.testing.FakeHealthConnectClient
import androidx.health.connect.client.testing.stubs.stub
import androidx.health.connect.client.units.*
import java.io.File
import java.time.Instant
import java.time.LocalDate
import java.time.LocalDateTime
import java.time.ZoneId
import java.time.ZoneOffset
import kotlinx.coroutines.test.runTest
import org.json.JSONArray
import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Test

/** What the app sends must be what the server's tests take in: both use tests/health_connect.json. */
class HealthReaderTest {
    private val zone = ZoneId.of("Europe/Vilnius")
    private val two = ZoneOffset.ofHours(2)
    private val meta = Metadata.manualEntry()

    private fun at(text: String) = Instant.parse("2026-03-${text}:00Z")

    private val everything = setOf("steps", "distance", "active_calories", "total_calories", "heart_rate",
        "resting_heart_rate", "heart_rate_variability", "oxygen_saturation", "respiratory_rate", "weight", "body_fat",
        "lean_body_mass", "vo2_max", "skin_temperature", "sleep", "exercise", "hydration", "nutrition")

    private suspend fun client() = FakeHealthConnectClient().apply {
        overrides.aggregateGroupByPeriod = stub(default = listOf(
            AggregationResultGroupedByPeriod(AggregationResult(metrics = mapOf(StepsRecord.COUNT_TOTAL to 8000L,
                DistanceRecord.DISTANCE_TOTAL to 6000.0, ActiveCaloriesBurnedRecord.ACTIVE_CALORIES_TOTAL to 400.0,
                TotalCaloriesBurnedRecord.ENERGY_TOTAL to 2300.0)),
                LocalDateTime.of(2026, 3, 19, 0, 0), LocalDateTime.of(2026, 3, 20, 0, 0)),
            AggregationResultGroupedByPeriod(AggregationResult(metrics = mapOf(StepsRecord.COUNT_TOTAL to 1234L)),
                LocalDateTime.of(2026, 3, 20, 0, 0), LocalDateTime.of(2026, 3, 21, 0, 0))))
        overrides.aggregateGroupByDuration = stub(default = listOf(AggregationResultGroupedByDuration(
            AggregationResult(metrics = mapOf(HeartRateRecord.BPM_AVG to 70L, HeartRateRecord.BPM_MIN to 60L, HeartRateRecord.BPM_MAX to 90L)),
            at("20T08:00"), at("20T08:15"), two)))
        overrides.aggregate = stub(AggregationResult(metrics = mapOf(DistanceRecord.DISTANCE_TOTAL to 5000.0,
            StepsRecord.COUNT_TOTAL to 5200L, HeartRateRecord.BPM_AVG to 150L, HeartRateRecord.BPM_MAX to 171L)))
        insertRecords(listOf(
            RestingHeartRateRecord(at("20T05:00"), two, 52, meta),
            HeartRateVariabilityRmssdRecord(at("20T05:01"), two, 45.5, meta),
            OxygenSaturationRecord(at("20T05:02"), two, Percentage(97.0), meta),
            RespiratoryRateRecord(at("20T05:03"), two, 14.0, meta),
            WeightRecord(at("20T05:04"), two, Mass.kilograms(80.5), meta),
            BodyFatRecord(at("20T05:05"), two, Percentage(18.0), meta),
            LeanBodyMassRecord(at("20T05:06"), two, Mass.kilograms(66.0), meta),
            Vo2MaxRecord(at("20T05:07"), two, meta, 47.0, Vo2MaxRecord.MEASUREMENT_METHOD_OTHER),
            SkinTemperatureRecord(at("20T00:00"), two, at("20T04:00"), two, meta, listOf(
                SkinTemperatureRecord.Delta(at("20T01:00"), TemperatureDelta.celsius(0.2)),
                SkinTemperatureRecord.Delta(at("20T02:00"), TemperatureDelta.celsius(0.4)))),
            SleepSessionRecord(at("19T21:00"), two, at("20T05:00"), two, meta, stages = listOf(
                SleepSessionRecord.Stage(at("19T21:00"), at("20T01:00"), SleepSessionRecord.STAGE_TYPE_LIGHT),
                SleepSessionRecord.Stage(at("20T01:00"), at("20T03:00"), SleepSessionRecord.STAGE_TYPE_DEEP),
                SleepSessionRecord.Stage(at("20T03:00"), at("20T05:00"), SleepSessionRecord.STAGE_TYPE_REM))),
            ExerciseSessionRecord(at("20T06:00"), two, at("20T06:30"), two, meta, ExerciseSessionRecord.EXERCISE_TYPE_RUNNING),
            HydrationRecord(at("20T07:00"), two, at("20T07:01"), two, Volume.milliliters(250.0), meta),
            NutritionRecord(at("20T07:30"), two, at("20T07:31"), two, meta, name = "Porridge", energy = Energy.kilocalories(350.0),
                protein = Mass.grams(12.0), totalCarbohydrate = Mass.grams(60.0), totalFat = Mass.grams(7.0), mealType = MealType.MEAL_TYPE_BREAKFAST),
            // Before the first day: not asked for.
            WeightRecord(at("10T05:04"), two, Mass.kilograms(99.0), meta)))
    }

    private suspend fun read(may: Set<String>) =
        HealthReader(client(), may, LocalDate.of(2026, 3, 19), at("20T09:00"), zone, "io.github.mindogo1.healthdash").all()

    private fun keys(o: JSONObject) = o.keys().asSequence().toSet()

    private fun plain(x: Any?): Any? = when (x) {
        is JSONObject -> keys(x).associateWith { plain(x.get(it)) }
        is JSONArray -> (0 until x.length()).map { plain(x.get(it)) }
        is Number -> x.toDouble()
        else -> x
    }

    @Test
    fun sendsWhatTheServerExpects() = runTest {
        val file = File("../../../tests/health_connect.json")
        val sent = JSONObject(read(everything).toString())
        if (System.getenv("WRITE_HEALTH_SAMPLE") != null) file.writeText(sent.toString(1) + "\n")
        assertEquals(plain(JSONObject(file.readText())), plain(sent))
    }

    @Test
    fun readsOnlyWhatIsAllowed() = runTest {
        assertEquals(setOf("weight", "sleep", "timezone"), keys(read(setOf("weight", "sleep"))))
        assertEquals(setOf("timezone"), keys(read(emptySet())))
    }
}
