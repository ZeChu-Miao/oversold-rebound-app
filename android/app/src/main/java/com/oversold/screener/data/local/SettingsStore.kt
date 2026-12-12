package com.oversold.screener.data.local

import android.content.Context
import androidx.datastore.preferences.core.edit
import androidx.datastore.preferences.core.stringPreferencesKey
import androidx.datastore.preferences.preferencesDataStore
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.flow.map

private val Context.dataStore by preferencesDataStore(name = "screener_settings")

data class AppSettings(
    val dataSourceUrl: String = "",
    val lastSyncedAt: String = "",
    val activeSourceLabel: String = "本地演示数据",
)

class SettingsStore(private val context: Context) {
    private val keyDataSourceUrl = stringPreferencesKey("data_source_url")
    private val keyLastSyncedAt = stringPreferencesKey("last_synced_at")
    private val keyActiveSourceLabel = stringPreferencesKey("active_source_label")

    val settingsFlow: Flow<AppSettings> = context.dataStore.data.map { prefs ->
        AppSettings(
            dataSourceUrl = prefs[keyDataSourceUrl].orEmpty(),
            lastSyncedAt = prefs[keyLastSyncedAt].orEmpty(),
            activeSourceLabel = prefs[keyActiveSourceLabel] ?: "本地演示数据",
        )
    }

    suspend fun current(): AppSettings = settingsFlow.first()

    suspend fun updateDataSourceUrl(url: String) {
        val normalized = url.trim().trimEnd('/')
        context.dataStore.edit { prefs ->
            prefs[keyDataSourceUrl] = normalized
            prefs[keyActiveSourceLabel] = if (normalized.isEmpty()) "本地演示数据" else "远端静态数据"
        }
    }

    suspend fun updateLastSync(syncedAt: String, sourceLabel: String) {
        context.dataStore.edit { prefs ->
            prefs[keyLastSyncedAt] = syncedAt
            prefs[keyActiveSourceLabel] = sourceLabel
        }
    }
}
