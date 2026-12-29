package io.github.mindogo1.healthdash

import androidx.health.connect.client.HealthConnectClient
import androidx.health.connect.client.records.HydrationRecord
import androidx.health.connect.client.records.metadata.DataOrigin
import androidx.health.connect.client.records.metadata.Metadata
import androidx.health.connect.client.request.ReadRecordsRequest
import androidx.health.connect.client.time.TimeRangeFilter
import androidx.health.connect.client.units.Volume
import java.time.Instant
import java.time.ZoneId
import kotlin.math.abs

class Drink(val id: String, val at: Instant, val ml: Double)

/**
 * Makes our own water records from `from` until now the same as the drinks logged in HealthDash: adds, corrects and
 * deletes. Never touches records of other apps. Returns how many were written and deleted.
 */
suspend fun writeWater(
    client: HealthConnectClient, own: String, drinks: List<Drink>, from: Instant, now: Instant, zone: ZoneId,
): Pair<Int, Int> {
    val wanted = drinks.filter { it.ml > 0 && it.at in from..now }.associateBy { "water-${it.id}" }
    val there = mutableMapOf<String, HydrationRecord>()
    var page: String? = null
    do {
        // Our records start a second early, because each has to have a duration.
        val res = client.readRecords(ReadRecordsRequest(HydrationRecord::class,
            TimeRangeFilter.between(from.minusSeconds(1), now.plusSeconds(1)), setOf(DataOrigin(own)), pageToken = page))
        res.records.forEach { r -> r.metadata.clientRecordId?.let { there[it] = r } }
        page = res.pageToken
    } while (!page.isNullOrEmpty())

    val changed = wanted.filter { (id, d) ->
        val r = there[id]
        r == null || abs(r.volume.inMilliliters - d.ml) > .5 || abs(r.endTime.toEpochMilli() - d.at.toEpochMilli()) > 1000
    }.map { (id, d) ->
        val offset = zone.rules.getOffset(d.at)
        // The same id with a newer version replaces the record.
        HydrationRecord(d.at.minusSeconds(1), offset, d.at, offset, Volume.milliliters(d.ml),
            Metadata.manualEntry(clientRecordId = id, clientRecordVersion = now.toEpochMilli()))
    }
    changed.chunked(500).forEach { client.insertRecords(it) }
    val gone = there.keys - wanted.keys
    gone.chunked(500).forEach { client.deleteRecords(HydrationRecord::class, emptyList(), it) }
    return changed.size to gone.size
}
