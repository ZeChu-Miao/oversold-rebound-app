package com.oversold.screener.util

import android.content.ClipData
import android.content.ClipboardManager
import android.content.Context
import android.content.Intent
import android.net.Uri
import android.widget.Toast
import com.oversold.screener.data.local.ScreenedStockEntity

/**
 * One-tap helpers to jump from a screened stock directly to external apps or F10 web pages
 * so the user can manually inspect fundamentals without automated fundamental filtering.
 */
object FundamentalNavigator {

    private const val EASTMONEY_PACKAGE = "com.eastmoney.android.berlin"
    private const val TONGHUASHUN_PACKAGE = "com.hexin.plat.android"

    fun eastmoneySecId(stock: ScreenedStockEntity): String {
        val marketCode = if (stock.exchange.equals("SH", ignoreCase = true)) "1" else "0"
        return "$marketCode.${stock.code}"
    }

    fun eastmoneyWebQuoteUrl(stock: ScreenedStockEntity): String {
        val suffix = if (stock.exchange.equals("SH", ignoreCase = true)) "1" else "2"
        return "https://emwap.eastmoney.com/quota/stock/index/${stock.code}$suffix"
    }

    fun eastmoneyF10Url(stock: ScreenedStockEntity): String {
        val prefix = if (stock.exchange.equals("SH", ignoreCase = true)) "SH" else "SZ"
        return "https://emweb.securities.eastmoney.com/pc_hsf10/pages/index.html?type=web&code=$prefix${stock.code}#/cwfx"
    }

    fun tonghuashunWebF10Url(stock: ScreenedStockEntity): String {
        return "https://basic.10jqka.com.cn/mobile/${stock.code}/"
    }

    fun openEastmoney(context: Context, stock: ScreenedStockEntity) {
        val deepLink = Uri.parse("eastmoney://page/quote?code=${eastmoneySecId(stock)}")
        val appIntent = Intent(Intent.ACTION_VIEW, deepLink).apply {
            setPackage(EASTMONEY_PACKAGE)
            addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
        }
        if (!tryStart(context, appIntent)) {
            openWebUrl(context, eastmoneyWebQuoteUrl(stock))
        }
    }

    fun openTonghuashun(context: Context, stock: ScreenedStockEntity) {
        val deepLink = Uri.parse("amihexin://stock?code=${stock.code}")
        val appIntent = Intent(Intent.ACTION_VIEW, deepLink).apply {
            setPackage(TONGHUASHUN_PACKAGE)
            addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
        }
        if (!tryStart(context, appIntent)) {
            openWebUrl(context, tonghuashunWebF10Url(stock))
        }
    }

    fun openWebF10(context: Context, stock: ScreenedStockEntity) {
        openWebUrl(context, eastmoneyF10Url(stock))
    }

    fun copyStockCode(context: Context, stock: ScreenedStockEntity) {
        val clipboard = context.getSystemService(Context.CLIPBOARD_SERVICE) as ClipboardManager
        clipboard.setPrimaryClip(ClipData.newPlainText("stock_code", stock.code))
        Toast.makeText(context, "已复制 ${stock.name} (${stock.code})", Toast.LENGTH_SHORT).show()
    }

    private fun openWebUrl(context: Context, url: String) {
        val webIntent = Intent(Intent.ACTION_VIEW, Uri.parse(url)).apply {
            addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
        }
        if (!tryStart(context, webIntent)) {
            Toast.makeText(context, "未找到可用的浏览器打开页面", Toast.LENGTH_SHORT).show()
        }
    }

    private fun tryStart(context: Context, intent: Intent): Boolean {
        return runCatching {
            context.startActivity(intent)
            true
        }.getOrDefault(false)
    }
}
