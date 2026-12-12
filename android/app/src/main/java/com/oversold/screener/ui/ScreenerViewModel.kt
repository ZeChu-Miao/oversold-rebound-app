package com.oversold.screener.ui

import androidx.lifecycle.ViewModel
import androidx.lifecycle.ViewModelProvider
import androidx.lifecycle.viewModelScope
import com.oversold.screener.data.local.AppSettings
import com.oversold.screener.data.local.ScreenedStockEntity
import com.oversold.screener.data.local.TradingDayEntity
import com.oversold.screener.data.repository.ScreenerRepository
import kotlinx.coroutines.ExperimentalCoroutinesApi
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.SharingStarted
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.combine
import kotlinx.coroutines.flow.flatMapLatest
import kotlinx.coroutines.flow.flowOf
import kotlinx.coroutines.flow.stateIn
import kotlinx.coroutines.launch

enum class TagFilter(val label: String) {
    ALL("全部"),
    CONSECUTIVE_2_PLUS("连续大跌"),
    ONE_LINE_ONLY("一字跌停"),
    EXCLUDE_ONE_LINE("排除一字跌停"),
}

enum class SortOrder(val label: String) {
    DROP_DEEPEST("按跌幅"),
    STREAK_LONGEST("按连跌天数"),
    CODE_ASC("按代码"),
}

data class ScreenerUiState(
    val tradingDays: List<TradingDayEntity> = emptyList(),
    val selectedDate: String = "",
    val latestDate: String = "",
    val rawDayStocks: List<ScreenedStockEntity> = emptyList(),
    val visibleStocks: List<ScreenedStockEntity> = emptyList(),
    val consecutiveCount: Int = 0,
    val oneLineCount: Int = 0,
    val tagFilter: TagFilter = TagFilter.ALL,
    val sortOrder: SortOrder = SortOrder.DROP_DEEPEST,
    val searchQuery: String = "",
    val isSyncing: Boolean = false,
    val statusMessage: String? = null,
    val errorMessage: String? = null,
    val settings: AppSettings = AppSettings(),
) {
    val isReviewingHistory: Boolean
        get() = selectedDate.isNotEmpty() && latestDate.isNotEmpty() && selectedDate != latestDate

    val selectedIndex: Int
        get() = tradingDays.indexOfFirst { it.date == selectedDate }

    val canStepOlder: Boolean
        get() = selectedIndex >= 0 && selectedIndex < tradingDays.lastIndex

    val canStepNewer: Boolean
        get() = selectedIndex > 0
}

@OptIn(ExperimentalCoroutinesApi::class)
class ScreenerViewModel(
    private val repository: ScreenerRepository,
) : ViewModel() {

    private val selectedDateFlow = MutableStateFlow("")
    private val tagFilterFlow = MutableStateFlow(TagFilter.ALL)
    private val sortOrderFlow = MutableStateFlow(SortOrder.DROP_DEEPEST)
    private val searchQueryFlow = MutableStateFlow("")
    private val syncStateFlow = MutableStateFlow(SyncUiStatus())

    private val tradingDaysFlow = repository.observeTradingDays()

    private val effectiveDateFlow = combine(tradingDaysFlow, selectedDateFlow) { days, chosen ->
        when {
            days.isEmpty() -> ""
            chosen.isNotEmpty() && days.any { it.date == chosen } -> chosen
            else -> days.first().date
        }
    }

    private val dayStocksFlow = effectiveDateFlow.flatMapLatest { date ->
        if (date.isEmpty()) flowOf(emptyList()) else repository.observeStocksForDate(date)
    }

    val uiState: StateFlow<ScreenerUiState> = combine(
        tradingDaysFlow,
        effectiveDateFlow,
        dayStocksFlow,
        combine(tagFilterFlow, sortOrderFlow, searchQueryFlow, ::FilterParams),
        combine(syncStateFlow, repository.observeSettings(), ::SyncAndSettings),
    ) { days, activeDate, rawStocks, filters, syncAndSettings ->
        val filtered = applyFiltersAndSort(rawStocks, filters)
        ScreenerUiState(
            tradingDays = days,
            selectedDate = activeDate,
            latestDate = days.firstOrNull()?.date.orEmpty(),
            rawDayStocks = rawStocks,
            visibleStocks = filtered,
            consecutiveCount = rawStocks.count { it.consecutiveDropDays >= 2 },
            oneLineCount = rawStocks.count { it.isOneLineLimitDown },
            tagFilter = filters.tagFilter,
            sortOrder = filters.sortOrder,
            searchQuery = filters.searchQuery,
            isSyncing = syncAndSettings.sync.isSyncing,
            statusMessage = syncAndSettings.sync.statusMessage,
            errorMessage = syncAndSettings.sync.errorMessage,
            settings = syncAndSettings.settings,
        )
    }.stateIn(
        scope = viewModelScope,
        started = SharingStarted.WhileSubscribed(5_000),
        initialValue = ScreenerUiState(isSyncing = true),
    )

    init {
        viewModelScope.launch {
            syncStateFlow.value = SyncUiStatus(isSyncing = true)
            runCatching { repository.ensureInitialized() }
                .onSuccess { report ->
                    val msg = if (report != null && report.isSampleMode) {
                        "已加载内置 1 年演示数据，可在设置中配置 GitHub 数据地址"
                    } else {
                        null
                    }
                    syncStateFlow.value = SyncUiStatus(isSyncing = false, statusMessage = msg)
                }
                .onFailure { err ->
                    syncStateFlow.value = SyncUiStatus(
                        isSyncing = false,
                        errorMessage = "初始化数据失败：${err.message ?: "未知错误"}",
                    )
                }
        }
    }

    fun selectDate(date: String) {
        selectedDateFlow.value = date
    }

    fun stepOlderTradingDay() {
        val state = uiState.value
        val idx = state.selectedIndex
        if (idx >= 0 && idx < state.tradingDays.lastIndex) {
            selectedDateFlow.value = state.tradingDays[idx + 1].date
        }
    }

    fun stepNewerTradingDay() {
        val state = uiState.value
        val idx = state.selectedIndex
        if (idx > 0) {
            selectedDateFlow.value = state.tradingDays[idx - 1].date
        }
    }

    fun jumpToLatestDate() {
        val latest = uiState.value.latestDate
        if (latest.isNotEmpty()) {
            selectedDateFlow.value = latest
        }
    }

    fun setTagFilter(filter: TagFilter) {
        tagFilterFlow.value = filter
    }

    fun cycleSortOrder() {
        val values = SortOrder.entries
        val next = values[(sortOrderFlow.value.ordinal + 1) % values.size]
        sortOrderFlow.value = next
    }

    fun setSearchQuery(query: String) {
        searchQueryFlow.value = query
    }

    fun clearBannerMessages() {
        syncStateFlow.value = syncStateFlow.value.copy(statusMessage = null, errorMessage = null)
    }

    fun syncNow(forceReset: Boolean = false) {
        if (syncStateFlow.value.isSyncing) return
        viewModelScope.launch {
            syncStateFlow.value = SyncUiStatus(isSyncing = true)
            runCatching { repository.syncNow(forceReset = forceReset) }
                .onSuccess { report ->
                    val modeText = if (report.isSampleMode) "演示数据" else "远端行情"
                    syncStateFlow.value = SyncUiStatus(
                        isSyncing = false,
                        statusMessage = "$modeText 同步完成：最新 ${report.latestDate}（共 ${report.totalTradingDays} 个交易日，更新 ${report.updatedMonths} 个月）",
                    )
                    if (forceReset && report.latestDate.isNotEmpty()) {
                        selectedDateFlow.value = report.latestDate
                    }
                }
                .onFailure { err ->
                    syncStateFlow.value = SyncUiStatus(
                        isSyncing = false,
                        errorMessage = "同步失败：${err.message ?: "请检查网络或数据地址"}",
                    )
                }
        }
    }

    fun updateDataSourceUrl(url: String) {
        viewModelScope.launch {
            syncStateFlow.value = SyncUiStatus(isSyncing = true)
            runCatching { repository.saveDataSourceAndSync(url) }
                .onSuccess { report ->
                    val label = if (report.isSampleMode) "已切换至内置演示数据" else "已连接远端数据并同步完成"
                    syncStateFlow.value = SyncUiStatus(
                        isSyncing = false,
                        statusMessage = "$label（最新 ${report.latestDate}）",
                    )
                    if (report.latestDate.isNotEmpty()) {
                        selectedDateFlow.value = report.latestDate
                    }
                }
                .onFailure { err ->
                    syncStateFlow.value = SyncUiStatus(
                        isSyncing = false,
                        errorMessage = "数据源同步失败：${err.message ?: "请确认地址指向含 manifest.json 的目录"}",
                    )
                }
        }
    }

    private fun applyFiltersAndSort(
        stocks: List<ScreenedStockEntity>,
        filters: FilterParams,
    ): List<ScreenedStockEntity> {
        val query = filters.searchQuery.trim().lowercase()
        val filtered = stocks.filter { stock ->
            val tagMatch = when (filters.tagFilter) {
                TagFilter.ALL -> true
                TagFilter.CONSECUTIVE_2_PLUS -> stock.consecutiveDropDays >= 2
                TagFilter.ONE_LINE_ONLY -> stock.isOneLineLimitDown
                TagFilter.EXCLUDE_ONE_LINE -> !stock.isOneLineLimitDown
            }
            val queryMatch = query.isEmpty() ||
                stock.code.contains(query) ||
                stock.name.lowercase().contains(query)
            tagMatch && queryMatch
        }

        return when (filters.sortOrder) {
            SortOrder.DROP_DEEPEST -> filtered.sortedWith(compareBy<ScreenedStockEntity> { it.pctChg }.thenBy { it.code })
            SortOrder.STREAK_LONGEST -> filtered.sortedWith(
                compareByDescending<ScreenedStockEntity> { it.consecutiveDropDays }
                    .thenBy { it.pctChg }
                    .thenBy { it.code }
            )
            SortOrder.CODE_ASC -> filtered.sortedBy { it.code }
        }
    }

    private data class FilterParams(
        val tagFilter: TagFilter,
        val sortOrder: SortOrder,
        val searchQuery: String,
    )

    private data class SyncUiStatus(
        val isSyncing: Boolean = false,
        val statusMessage: String? = null,
        val errorMessage: String? = null,
    )

    private data class SyncAndSettings(
        val sync: SyncUiStatus,
        val settings: AppSettings,
    )

    class Factory(private val repository: ScreenerRepository) : ViewModelProvider.Factory {
        @Suppress("UNCHECKED_CAST")
        override fun <T : ViewModel> create(modelClass: Class<T>): T {
            return ScreenerViewModel(repository) as T
        }
    }
}
