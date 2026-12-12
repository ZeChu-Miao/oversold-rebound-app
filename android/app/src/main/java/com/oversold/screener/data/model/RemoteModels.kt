package com.oversold.screener.data.model

import kotlinx.serialization.Serializable

@Serializable
data class ManifestDto(
    val schemaVersion: Int = 1,
    val generatedAt: String = "",
    val latestDate: String = "",
    val windowStartDate: String = "",
    val tradingDates: List<String> = emptyList(),
    val months: Map<String, MonthMetaDto> = emptyMap(),
)

@Serializable
data class MonthMetaDto(
    val file: String,
    val sha256: String,
    val days: Int = 0,
    val records: Int = 0,
)

@Serializable
data class MonthDataDto(
    val month: String,
    val days: Map<String, List<StockItemDto>> = emptyMap(),
)

@Serializable
data class StockItemDto(
    val code: String,
    val name: String,
    val exchange: String,
    val close: Double,
    val preClose: Double,
    val pctChg: Double,
    val consecutiveDropDays: Int,
    val isOneLineLimitDown: Boolean,
)
