package io.github.mindogo1.healthdash

import androidx.health.connect.client.records.HydrationRecord
import androidx.health.connect.client.records.metadata.Metadata
import androidx.health.connect.client.request.ReadRecordsRequest
import androidx.health.connect.client.testing.FakeHealthConnectClient
import androidx.health.connect.client.time.TimeRangeFilter
import androidx.health.connect.client.units.Volume
import java.time.Instant
import java.time.LocalDate
import java.time.ZoneId
import java.time.ZoneOffset
import kotlinx.coroutines.test.runTest
import org.junit.Assert.assertEquals
import org.junit.Test

class HealthWaterTest {
    private val own = "io.github.mindogo1.healthdash"
    private val zone = ZoneId.of("Europe/Vilnius")
    private fun at(text: String) = Instant.parse("2026-03-${text}:00Z")
    private val now = at("20T12:00")
    private val from = LocalDate.of(2026, 3, 1).atStartOfDay(zone).toInstant()

    private suspend fun FakeHealthConnectClient.all() = readRecords(ReadRecordsRequest(HydrationRecord::class,
        TimeRangeFilter.between(at("01T00:00").minusSeconds(99999999), now.plusSeconds(9)))).records.sortedBy { it.startTime }
        .map { it.metadata.clientRecordId to it.volume.inMilliliters }

    @Test
    fun followsWhatIsLogged() = runTest {
        val client = FakeHealthConnectClient(own)
        suspend fun write(vararg drinks: Drink) = writeWater(client, own, drinks.toList(), from, now, zone)
        client.insertRecords(listOf(HydrationRecord(at("02T07:59"), ZoneOffset.UTC, at("02T08:00"), ZoneOffset.UTC,
            Volume.milliliters(100.0), Metadata.manualEntry())))  // without our mark: left alone
        val a = Drink("1", at("20T08:00"), 250.0)
        val b = Drink("2", at("20T12:00"), 500.0) // just now
        assertEquals(2 to 0, write(a, b, Drink("3", at("20T13:00"), 300.0), Drink("4", at("20T09:00"), 0.0)))
        assertEquals(0 to 0, write(a, b))
        assertEquals(1 to 0, write(a, Drink("2", b.at, 400.0)))
        assertEquals(listOf(null to 100.0, "water-1" to 250.0, "water-2" to 400.0), client.all())
        assertEquals(1 to 1, write(Drink("2", at("19T12:00"), 400.0)))
        assertEquals(listOf(null to 100.0, "water-2" to 400.0), client.all())
        assertEquals(0 to 1, write())
    }

    @Test
    fun isNotReadBack() = runTest {
        val client = FakeHealthConnectClient(own)
        writeWater(client, own, listOf(Drink("1", at("20T08:00"), 250.0)), from, now, zone)
        fun read(name: String) = HealthReader(client, setOf("hydration"), LocalDate.of(2026, 3, 1), now, zone, name)
        assertEquals(0, read(own).all().getJSONArray("hydration").length())
        assertEquals(1, read("another.app").all().getJSONArray("hydration").length())
    }
}
