package com.oversold.screener

import android.app.Application
import com.oversold.screener.data.local.ScreenerDatabase
import com.oversold.screener.data.local.SettingsStore
import com.oversold.screener.data.repository.ScreenerRepository

class ScreenerApp : Application() {
    val repository: ScreenerRepository by lazy {
        val db = ScreenerDatabase.getInstance(this)
        val settings = SettingsStore(this)
        ScreenerRepository(
            context = this,
            dao = db.screenerDao(),
            settingsStore = settings,
        )
    }
}
