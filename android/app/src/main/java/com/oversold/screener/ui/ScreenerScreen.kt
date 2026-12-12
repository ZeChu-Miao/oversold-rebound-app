package com.oversold.screener.ui

import androidx.compose.foundation.clickable
import androidx.compose.foundation.isSystemInDarkTheme
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyRow
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.KeyboardArrowLeft
import androidx.compose.material.icons.automirrored.filled.KeyboardArrowRight
import androidx.compose.material.icons.automirrored.outlined.Sort
import androidx.compose.material.icons.outlined.CalendarMonth
import androidx.compose.material.icons.outlined.Close
import androidx.compose.material.icons.outlined.Refresh
import androidx.compose.material.icons.outlined.Search
import androidx.compose.material.icons.outlined.Settings
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.FilterChip
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Scaffold
import androidx.compose.material3.SnackbarHost
import androidx.compose.material3.SnackbarHostState
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.TopAppBar
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import com.oversold.screener.data.local.ScreenedStockEntity
import com.oversold.screener.ui.theme.DropGreenDark
import com.oversold.screener.ui.theme.DropGreenLight
import com.oversold.screener.ui.theme.LimitDownBadgeBgDark
import com.oversold.screener.ui.theme.LimitDownBadgeBgLight
import com.oversold.screener.ui.theme.LimitDownBadgeFgDark
import com.oversold.screener.ui.theme.LimitDownBadgeFgLight
import com.oversold.screener.ui.theme.ReviewBannerBgDark
import com.oversold.screener.ui.theme.ReviewBannerBgLight
import com.oversold.screener.ui.theme.ReviewBannerFgDark
import com.oversold.screener.ui.theme.ReviewBannerFgLight
import com.oversold.screener.ui.theme.StreakBadgeBgDark
import com.oversold.screener.ui.theme.StreakBadgeBgLight
import com.oversold.screener.ui.theme.StreakBadgeFgDark
import com.oversold.screener.ui.theme.StreakBadgeFgLight
import java.util.Locale

@Composable
fun dropColor(): Color = if (isSystemInDarkTheme()) DropGreenDark else DropGreenLight

@Composable
fun StreakTagPill(days: Int) {
    val dark = isSystemInDarkTheme()
    Surface(
        shape = RoundedCornerShape(6.dp),
        color = if (dark) StreakBadgeBgDark else StreakBadgeBgLight,
    ) {
        Text(
            text = "连续${days}天",
            style = MaterialTheme.typography.labelSmall,
            fontWeight = FontWeight.SemiBold,
            color = if (dark) StreakBadgeFgDark else StreakBadgeFgLight,
            modifier = Modifier.padding(horizontal = 7.dp, vertical = 2.dp),
        )
    }
}

@Composable
fun OneLineLimitDownPill() {
    val dark = isSystemInDarkTheme()
    Surface(
        shape = RoundedCornerShape(6.dp),
        color = if (dark) LimitDownBadgeBgDark else LimitDownBadgeBgLight,
    ) {
        Text(
            text = "一字跌停",
            style = MaterialTheme.typography.labelSmall,
            fontWeight = FontWeight.SemiBold,
            color = if (dark) LimitDownBadgeFgDark else LimitDownBadgeFgLight,
            modifier = Modifier.padding(horizontal = 7.dp, vertical = 2.dp),
        )
    }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun ScreenerScreen(viewModel: ScreenerViewModel) {
    val state by viewModel.uiState.collectAsStateWithLifecycle()
    val snackbarHostState = remember { SnackbarHostState() }

    var showDatePicker by remember { mutableStateOf(false) }
    var showSettings by remember { mutableStateOf(false) }
    var showSearchBar by remember { mutableStateOf(false) }
    var activeStock by remember { mutableStateOf<ScreenedStockEntity?>(null) }

    LaunchedEffect(state.statusMessage, state.errorMessage) {
        val message = state.errorMessage ?: state.statusMessage
        if (message != null) {
            snackbarHostState.showSnackbar(message)
            viewModel.clearBannerMessages()
        }
    }

    Scaffold(
        snackbarHost = { SnackbarHost(snackbarHostState) },
        topBar = {
            TopAppBar(
                title = {
                    Column {
                        Text(
                            text = "超跌主板",
                            fontWeight = FontWeight.Bold,
                        )
                        Text(
                            text = "A 股主板 · 收盘跌幅 > 7%",
                            style = MaterialTheme.typography.labelSmall,
                            color = MaterialTheme.colorScheme.onSurfaceVariant,
                        )
                    }
                },
                actions = {
                    IconButton(
                        onClick = {
                            showSearchBar = !showSearchBar
                            if (!showSearchBar) viewModel.setSearchQuery("")
                        },
                    ) {
                        Icon(
                            imageVector = if (showSearchBar) Icons.Outlined.Close else Icons.Outlined.Search,
                            contentDescription = "搜索",
                        )
                    }
                    IconButton(
                        onClick = { viewModel.syncNow(forceReset = false) },
                        enabled = !state.isSyncing,
                    ) {
                        if (state.isSyncing) {
                            CircularProgressIndicator(
                                modifier = Modifier.size(20.dp),
                                strokeWidth = 2.dp,
                            )
                        } else {
                            Icon(Icons.Outlined.Refresh, contentDescription = "同步最新数据")
                        }
                    }
                    IconButton(onClick = { showSettings = true }) {
                        Icon(Icons.Outlined.Settings, contentDescription = "数据源设置")
                    }
                },
            )
        },
    ) { innerPadding ->
        Column(
            modifier = Modifier
                .fillMaxSize()
                .padding(innerPadding),
        ) {
            DateReviewBar(
                selectedDate = state.selectedDate,
                canStepOlder = state.canStepOlder,
                canStepNewer = state.canStepNewer,
                isReviewingHistory = state.isReviewingHistory,
                onStepOlder = viewModel::stepOlderTradingDay,
                onStepNewer = viewModel::stepNewerTradingDay,
                onOpenDatePicker = { showDatePicker = true },
                onJumpLatest = viewModel::jumpToLatestDate,
            )

            if (state.isReviewingHistory) {
                ReviewHistoryBanner(date = state.selectedDate)
            }

            if (showSearchBar) {
                OutlinedTextField(
                    value = state.searchQuery,
                    onValueChange = viewModel::setSearchQuery,
                    placeholder = { Text("按代码或名称过滤当日结果") },
                    singleLine = true,
                    modifier = Modifier
                        .fillMaxWidth()
                        .padding(horizontal = 16.dp, vertical = 6.dp),
                )
            }

            SummaryAndTagFilters(
                totalCount = state.rawDayStocks.size,
                consecutiveCount = state.consecutiveCount,
                oneLineCount = state.oneLineCount,
                activeFilter = state.tagFilter,
                sortOrder = state.sortOrder,
                onSelectFilter = viewModel::setTagFilter,
                onCycleSort = viewModel::cycleSortOrder,
            )

            when {
                state.isSyncing && state.tradingDays.isEmpty() -> {
                    Box(
                        modifier = Modifier.fillMaxSize(),
                        contentAlignment = Alignment.Center,
                    ) {
                        Column(horizontalAlignment = Alignment.CenterHorizontally) {
                            CircularProgressIndicator()
                            Spacer(modifier = Modifier.height(12.dp))
                            Text("正在加载近 1 年主板数据...")
                        }
                    }
                }

                state.visibleStocks.isEmpty() -> {
                    Box(
                        modifier = Modifier
                            .fillMaxSize()
                            .padding(32.dp),
                        contentAlignment = Alignment.Center,
                    ) {
                        Column(horizontalAlignment = Alignment.CenterHorizontally) {
                            Text(
                                text = if (state.rawDayStocks.isEmpty()) {
                                    "当日无收盘跌幅 > 7% 的 A 股主板个股"
                                } else {
                                    "当前筛选条件下无匹配个股"
                                },
                                style = MaterialTheme.typography.bodyMedium,
                                color = MaterialTheme.colorScheme.onSurfaceVariant,
                            )
                            if (state.tagFilter != TagFilter.ALL) {
                                Spacer(modifier = Modifier.height(8.dp))
                                TextButton(onClick = { viewModel.setTagFilter(TagFilter.ALL) }) {
                                    Text("查看当日全部结果")
                                }
                            }
                        }
                    }
                }

                else -> {
                    LazyColumn(
                        modifier = Modifier.fillMaxSize(),
                        contentPadding = PaddingValues(horizontal = 16.dp, vertical = 8.dp),
                        verticalArrangement = Arrangement.spacedBy(8.dp),
                    ) {
                        items(
                            items = state.visibleStocks,
                            key = { "${it.date}-${it.exchange}-${it.code}" },
                        ) { stock ->
                            StockRowCard(
                                stock = stock,
                                onClick = { activeStock = stock },
                            )
                        }
                    }
                }
            }
        }
    }

    if (showDatePicker && state.tradingDays.isNotEmpty()) {
        TradingDatePickerSheet(
            tradingDays = state.tradingDays,
            selectedDate = state.selectedDate,
            onSelectDate = viewModel::selectDate,
            onDismiss = { showDatePicker = false },
        )
    }

    activeStock?.let { stock ->
        FundamentalLaunchSheet(
            stock = stock,
            onDismiss = { activeStock = null },
        )
    }

    if (showSettings) {
        DataSourceSettingsDialog(
            settings = state.settings,
            cachedDayCount = state.tradingDays.size,
            oldestDate = state.tradingDays.lastOrNull()?.date.orEmpty(),
            latestDate = state.tradingDays.firstOrNull()?.date.orEmpty(),
            onSaveUrl = viewModel::updateDataSourceUrl,
            onForceFullSync = { viewModel.syncNow(forceReset = true) },
            onDismiss = { showSettings = false },
        )
    }
}

@Composable
private fun DateReviewBar(
    selectedDate: String,
    canStepOlder: Boolean,
    canStepNewer: Boolean,
    isReviewingHistory: Boolean,
    onStepOlder: () -> Unit,
    onStepNewer: () -> Unit,
    onOpenDatePicker: () -> Unit,
    onJumpLatest: () -> Unit,
) {
    Surface(
        color = MaterialTheme.colorScheme.surface,
        tonalElevation = 1.dp,
        modifier = Modifier.fillMaxWidth(),
    ) {
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .padding(horizontal = 8.dp, vertical = 6.dp),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.SpaceBetween,
        ) {
            IconButton(onClick = onStepOlder, enabled = canStepOlder) {
                Icon(Icons.AutoMirrored.Filled.KeyboardArrowLeft, contentDescription = "上一个交易日")
            }

            Row(
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(6.dp),
                modifier = Modifier
                    .clickable(enabled = selectedDate.isNotEmpty(), onClick = onOpenDatePicker)
                    .padding(horizontal = 10.dp, vertical = 6.dp),
            ) {
                Icon(
                    imageVector = Icons.Outlined.CalendarMonth,
                    contentDescription = "选择历史日期",
                    tint = MaterialTheme.colorScheme.primary,
                    modifier = Modifier.size(18.dp),
                )
                Text(
                    text = if (selectedDate.isEmpty()) {
                        "暂无交易日"
                    } else {
                        "$selectedDate ${formatChineseWeekday(selectedDate)}"
                    },
                    style = MaterialTheme.typography.titleSmall,
                    fontWeight = FontWeight.SemiBold,
                )
            }

            Row(verticalAlignment = Alignment.CenterVertically) {
                if (isReviewingHistory) {
                    TextButton(onClick = onJumpLatest) {
                        Text("最新", style = MaterialTheme.typography.labelMedium)
                    }
                }
                IconButton(onClick = onStepNewer, enabled = canStepNewer) {
                    Icon(Icons.AutoMirrored.Filled.KeyboardArrowRight, contentDescription = "下一个交易日")
                }
            }
        }
    }
}

@Composable
private fun ReviewHistoryBanner(date: String) {
    val dark = isSystemInDarkTheme()
    Surface(
        color = if (dark) ReviewBannerBgDark else ReviewBannerBgLight,
        modifier = Modifier.fillMaxWidth(),
    ) {
        Text(
            text = "历史复盘 · $date 收盘结果（点击个股可跳转查看基本面）",
            style = MaterialTheme.typography.labelMedium,
            color = if (dark) ReviewBannerFgDark else ReviewBannerFgLight,
            modifier = Modifier.padding(horizontal = 16.dp, vertical = 6.dp),
        )
    }
}

@Composable
private fun SummaryAndTagFilters(
    totalCount: Int,
    consecutiveCount: Int,
    oneLineCount: Int,
    activeFilter: TagFilter,
    sortOrder: SortOrder,
    onSelectFilter: (TagFilter) -> Unit,
    onCycleSort: () -> Unit,
) {
    Column(
        modifier = Modifier
            .fillMaxWidth()
            .padding(top = 8.dp),
    ) {
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .padding(horizontal = 16.dp),
            horizontalArrangement = Arrangement.SpaceBetween,
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Text(
                text = "共 $totalCount 只 · 连跌 $consecutiveCount · 一字跌停 $oneLineCount",
                style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
            )
            Row(
                verticalAlignment = Alignment.CenterVertically,
                modifier = Modifier
                    .clickable(onClick = onCycleSort)
                    .padding(vertical = 4.dp, horizontal = 4.dp),
            ) {
                Icon(
                    imageVector = Icons.AutoMirrored.Outlined.Sort,
                    contentDescription = "切换排序",
                    tint = MaterialTheme.colorScheme.primary,
                    modifier = Modifier.size(16.dp),
                )
                Spacer(modifier = Modifier.width(4.dp))
                Text(
                    text = sortOrder.label,
                    style = MaterialTheme.typography.labelMedium,
                    color = MaterialTheme.colorScheme.primary,
                    fontWeight = FontWeight.Medium,
                )
            }
        }

        LazyRow(
            contentPadding = PaddingValues(horizontal = 16.dp, vertical = 6.dp),
            horizontalArrangement = Arrangement.spacedBy(8.dp),
        ) {
            items(TagFilter.entries) { filter ->
                FilterChip(
                    selected = activeFilter == filter,
                    onClick = { onSelectFilter(filter) },
                    label = { Text(filter.label) },
                )
            }
        }
    }
}

@Composable
private fun StockRowCard(
    stock: ScreenedStockEntity,
    onClick: () -> Unit,
) {
    Card(
        shape = RoundedCornerShape(12.dp),
        colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surface),
        elevation = CardDefaults.cardElevation(defaultElevation = 0.5.dp),
        modifier = Modifier
            .fillMaxWidth()
            .clickable(onClick = onClick),
    ) {
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .padding(horizontal = 14.dp, vertical = 12.dp),
            horizontalArrangement = Arrangement.SpaceBetween,
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Column(
                modifier = Modifier.weight(1f),
                verticalArrangement = Arrangement.spacedBy(5.dp),
            ) {
                Row(
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(6.dp),
                ) {
                    Text(
                        text = stock.name,
                        style = MaterialTheme.typography.titleSmall,
                        fontWeight = FontWeight.SemiBold,
                    )
                    Surface(
                        shape = RoundedCornerShape(4.dp),
                        color = MaterialTheme.colorScheme.surfaceVariant,
                    ) {
                        Text(
                            text = if (stock.exchange == "SH") "沪" else "深",
                            style = MaterialTheme.typography.labelSmall,
                            color = MaterialTheme.colorScheme.onSurfaceVariant,
                            modifier = Modifier.padding(horizontal = 4.dp, vertical = 1.dp),
                        )
                    }
                    Text(
                        text = stock.code,
                        style = MaterialTheme.typography.bodySmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                    )
                }

                if (stock.consecutiveDropDays >= 2 || stock.isOneLineLimitDown) {
                    Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                        if (stock.consecutiveDropDays >= 2) {
                            StreakTagPill(days = stock.consecutiveDropDays)
                        }
                        if (stock.isOneLineLimitDown) {
                            OneLineLimitDownPill()
                        }
                    }
                }
            }

            Column(horizontalAlignment = Alignment.End) {
                Text(
                    text = String.format(Locale.US, "%.2f%%", stock.pctChg),
                    style = MaterialTheme.typography.titleMedium,
                    fontWeight = FontWeight.Bold,
                    color = dropColor(),
                )
                Spacer(modifier = Modifier.height(2.dp))
                Text(
                    text = String.format(Locale.US, "%.2f", stock.close),
                    style = MaterialTheme.typography.bodySmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                )
            }
        }
    }
}
