package com.oversold.screener.data.local

import androidx.room.Entity
import androidx.room.Index
import androidx.room.PrimaryKey

@Entity(tableName = "trading_days")
data class TradingDayEntity(
    @PrimaryKey
    val date: String, // YYYY-MM-DD
    val month: String, // YYYY-MM
    val stockCount: Int,
)

@Entity(
    tableName = "screened_stocks",
    primaryKeys = ["date", "exchange", "code"],
    indices = [
        Index(value = ["date"]),
        Index(value = ["month"]),
    ],
)
data class ScreenedStockEntity(
    val date: String,
    val month: String,
    val code: String,
    val name: String,
    val exchange: String, // "SH" or "SZ"
    val close: Double,
    val preClose: Double,
    val pctChg: Double,
    val consecutiveDropDays: Int,
    val isOneLineLimitDown: Boolean,
)

@Entity(tableName = "synced_months")
data class SyncedMonthEntity(
    @PrimaryKey
    val month: String,
    val sha256: String,
    val syncedAtEpochMs: Long,
)
