package com.oversold.screener.data.local

import androidx.room.Dao
import androidx.room.Insert
import androidx.room.OnConflictStrategy
import androidx.room.Query
import androidx.room.Transaction
import kotlinx.coroutines.flow.Flow

@Dao
interface ScreenerDao {
    @Query("SELECT * FROM trading_days ORDER BY date DESC")
    fun observeTradingDays(): Flow<List<TradingDayEntity>>

    @Query("SELECT * FROM screened_stocks WHERE date = :date ORDER BY pctChg ASC, code ASC")
    fun observeStocksForDate(date: String): Flow<List<ScreenedStockEntity>>

    @Query("SELECT * FROM synced_months")
    suspend fun getSyncedMonths(): List<SyncedMonthEntity>

    @Query("SELECT COUNT(*) FROM trading_days")
    suspend fun getTradingDayCount(): Int

    @Insert(onConflict = OnConflictStrategy.REPLACE)
    suspend fun insertTradingDays(days: List<TradingDayEntity>)

    @Insert(onConflict = OnConflictStrategy.REPLACE)
    suspend fun insertStocks(stocks: List<ScreenedStockEntity>)

    @Insert(onConflict = OnConflictStrategy.REPLACE)
    suspend fun upsertSyncedMonth(month: SyncedMonthEntity)

    @Query("DELETE FROM trading_days WHERE month = :month")
    suspend fun deleteTradingDaysByMonth(month: String)

    @Query("DELETE FROM screened_stocks WHERE month = :month")
    suspend fun deleteStocksByMonth(month: String)

    @Query("DELETE FROM synced_months WHERE month = :month")
    suspend fun deleteSyncedMonth(month: String)

    @Query("DELETE FROM trading_days")
    suspend fun clearTradingDays()

    @Query("DELETE FROM screened_stocks")
    suspend fun clearStocks()

    @Query("DELETE FROM synced_months")
    suspend fun clearSyncedMonths()

    @Transaction
    suspend fun replaceMonthData(
        month: String,
        days: List<TradingDayEntity>,
        stocks: List<ScreenedStockEntity>,
        meta: SyncedMonthEntity,
    ) {
        deleteTradingDaysByMonth(month)
        deleteStocksByMonth(month)
        insertTradingDays(days)
        insertStocks(stocks)
        upsertSyncedMonth(meta)
    }

    @Transaction
    suspend fun deleteMonthData(month: String) {
        deleteTradingDaysByMonth(month)
        deleteStocksByMonth(month)
        deleteSyncedMonth(month)
    }

    @Transaction
    suspend fun clearAll() {
        clearTradingDays()
        clearStocks()
        clearSyncedMonths()
    }
}
