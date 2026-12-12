package com.oversold.screener

import com.oversold.screener.data.local.ScreenedStockEntity
import com.oversold.screener.util.FundamentalNavigator
import org.junit.Assert.assertEquals
import org.junit.Test

class FundamentalNavigatorTest {

    @Test
    fun buildsShanghaiAndShenzhenExternalLinksCorrectly() {
        val shStock = ScreenedStockEntity(
            date = "2026-12-11",
            month = "2026-12",
            code = "600519",
            name = "贵州茅台",
            exchange = "SH",
            close = 1400.0,
            preClose = 1520.0,
            pctChg = -7.89,
            consecutiveDropDays = 2,
            isOneLineLimitDown = false,
        )
        val szStock = shStock.copy(
            code = "000002",
            name = "万科A",
            exchange = "SZ",
        )

        assertEquals("1.600519", FundamentalNavigator.eastmoneySecId(shStock))
        assertEquals("0.000002", FundamentalNavigator.eastmoneySecId(szStock))
        assertEquals(
            "https://emwap.eastmoney.com/quota/stock/index/6005191",
            FundamentalNavigator.eastmoneyWebQuoteUrl(shStock),
        )
        assertEquals(
            "https://emwap.eastmoney.com/quota/stock/index/0000022",
            FundamentalNavigator.eastmoneyWebQuoteUrl(szStock),
        )
        assertEquals(
            "https://emweb.securities.eastmoney.com/pc_hsf10/pages/index.html?type=web&code=SH600519#/cwfx",
            FundamentalNavigator.eastmoneyF10Url(shStock),
        )
        assertEquals(
            "https://basic.10jqka.com.cn/mobile/000002/",
            FundamentalNavigator.tonghuashunWebF10Url(szStock),
        )
    }
}
