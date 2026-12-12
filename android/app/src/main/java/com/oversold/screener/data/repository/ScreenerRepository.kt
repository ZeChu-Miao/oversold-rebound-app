package com.oversold.screener.data.repository

import android.content.Context
import com.oversold.screener.data.local.AppSettings
import com.oversold.screener.data.local.ScreenedStockEntity
import com.oversold.screener.data.local.ScreenerDao
import com.oversold.screener.data.local.SettingsStore
import com.oversold.screener.data.local.SyncedMonthEntity
import com.oversold.screener.data.local.TradingDayEntity
import com.oversold.screener.data.remote.BundledSampleDataSource
import com.oversold.screener.data.remote.RemoteStaticDataSource
import com.oversold.screener.data.remote.ScreenerDataSource
import kotlinx.coroutines.flow.Flow
import java.time.ZoneId
import java.time.ZonedDateTime
import java.time.format.DateTimeFormatter

data class SyncReport(
    val latestDate: String,
    val totalTradingDays: Int,
    val updatedMonths: Int,
    val prunedMonths: Int,
    val isSampleMode: Boolean,
)

class ScreenerRepository(
    private val context: Context,
    private val dao: ScreenerDao,
    private val settingsStore: SettingsStore,
) {
    fun observeTradingDays(): Flow<List<TradingDayEntity>> = dao.observeTradingDays()

    fun observeStocksForDate(date: String): Flow<List<ScreenedStockEntity>> =
        dao.observeStocksForDate(date)

    fun observeSettings(): Flow<AppSettings> = settingsStore.settingsFlow

    suspend fun ensureInitialized(): SyncReport? {
        if (dao.getTradingDayCount() > 0) {
            return null
        }
        return syncNow(forceReset = false)
    }

    suspend fun saveDataSourceAndSync(url: String): SyncReport {
        val previous = settingsStore.current().dataSourceUrl
        val normalized = url.trim().trimEnd('/')
        settingsStore.updateDataSourceUrl(normalized)
        val sourceChanged = previous != normalized
        return syncNow(forceReset = sourceChanged)
    }

    suspend fun syncNow(forceReset: Boolean = false): SyncReport {
        val settings = settingsStore.current()
        val isSample = settings.dataSourceUrl.isBlank()
        val source: ScreenerDataSource = if (isSample) {
            BundledSampleDataSource(context)
        } else {
            RemoteStaticDataSource(settings.dataSourceUrl)
        }

        if (forceReset) {
            dao.clearAll()
        }

        val manifest = source.fetchManifest()
        val existingByMonth = dao.getSyncedMonths().associateBy { it.month }
        val remoteMonths = manifest.months

        var prunedCount = 0
        for (localMonth in existingByMonth.keys) {
            if (localMonth !in remoteMonths) {
                dao.deleteMonthData(localMonth)
                prunedCount++
            }
        }

        var updatedCount = 0
        val nowMs = System.currentTimeMillis()
        for ((monthKey, meta) in remoteMonths) {
            val cached = existingByMonth[monthKey]
            if (!forceReset && cached != null && cached.sha256 == meta.sha256) {
                continue
            }
            val monthData = source.fetchMonth(meta.file)
            val dayEntities = mutableListOf<TradingDayEntity>()
            val stockEntities = mutableListOf<ScreenedStockEntity>()

            for ((tradeDate, items) in monthData.days) {
                dayEntities.add(
                    TradingDayEntity(
                        date = tradeDate,
                        month = monthKey,
                        stockCount = items.size,
                    )
                )
                for (item in items) {
                    stockEntities.add(
                        ScreenedStockEntity(
                            date = tradeDate,
                            month = monthKey,
                            code = item.code,
                            name = item.name,
                            exchange = item.exchange.uppercase(),
                            close = item.close,
                            preClose = item.preClose,
                            pctChg = item.pctChg,
                            consecutiveDropDays = item.consecutiveDropDays,
                            isOneLineLimitDown = item.isOneLineLimitDown,
                        )
                    )
                }
            }

            dao.replaceMonthData(
                month = monthKey,
                days = dayEntities,
                stocks = stockEntities,
                meta = SyncedMonthEntity(
                    month = monthKey,
                    sha256 = meta.sha256,
                    syncedAtEpochMs = nowMs,
                ),
            )
            updatedCount++
        }

        val syncedLabel = ZonedDateTime.now(ZoneId.systemDefault())
            .format(DateTimeFormatter.ofPattern("yyyy-MM-dd HH:mm"))
        settingsStore.updateLastSync(
            syncedAt = syncedLabel,
            sourceLabel = if (isSample) "本地演示数据" else "远端静态数据",
        )

        return SyncReport(
            latestDate = manifest.latestDate,
            totalTradingDays = manifest.tradingDates.size,
            updatedMonths = updatedCount,
            prunedMonths = prunedCount,
            isSampleMode = isSample,
        )
    }
}
