package com.oversold.screener.data.remote

import android.content.Context
import com.oversold.screener.data.model.ManifestDto
import com.oversold.screener.data.model.MonthDataDto
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import kotlinx.serialization.json.Json
import okhttp3.OkHttpClient
import okhttp3.Request
import java.io.IOException
import java.util.concurrent.TimeUnit

interface ScreenerDataSource {
    suspend fun fetchManifest(): ManifestDto
    suspend fun fetchMonth(relativeFile: String): MonthDataDto
}

private val sharedJson = Json {
    ignoreUnknownKeys = true
    isLenient = true
}

class RemoteStaticDataSource(
    baseUrl: String,
    private val client: OkHttpClient = defaultClient,
) : ScreenerDataSource {

    private val normalizedBaseUrl = baseUrl.trim().trimEnd('/')

    override suspend fun fetchManifest(): ManifestDto {
        val text = getText("$normalizedBaseUrl/manifest.json")
        return sharedJson.decodeFromString(ManifestDto.serializer(), text)
    }

    override suspend fun fetchMonth(relativeFile: String): MonthDataDto {
        val cleanPath = relativeFile.trimStart('/')
        val text = getText("$normalizedBaseUrl/$cleanPath")
        return sharedJson.decodeFromString(MonthDataDto.serializer(), text)
    }

    private suspend fun getText(url: String): String = withContext(Dispatchers.IO) {
        val request = Request.Builder()
            .url(url)
            .header("Accept", "application/json")
            .header("Cache-Control", "no-cache")
            .build()

        client.newCall(request).execute().use { response ->
            if (!response.isSuccessful) {
                throw IOException("HTTP ${response.code} while requesting $url")
            }
            response.body?.string() ?: throw IOException("Empty response body from $url")
        }
    }

    companion object {
        private val defaultClient: OkHttpClient by lazy {
            OkHttpClient.Builder()
                .connectTimeout(15, TimeUnit.SECONDS)
                .readTimeout(25, TimeUnit.SECONDS)
                .build()
        }
    }
}

class BundledSampleDataSource(
    private val context: Context,
    private val assetRoot: String = "sample_data",
) : ScreenerDataSource {

    override suspend fun fetchManifest(): ManifestDto = withContext(Dispatchers.IO) {
        val text = context.assets.open("$assetRoot/manifest.json").bufferedReader().use { it.readText() }
        sharedJson.decodeFromString(ManifestDto.serializer(), text)
    }

    override suspend fun fetchMonth(relativeFile: String): MonthDataDto = withContext(Dispatchers.IO) {
        val cleanPath = relativeFile.trimStart('/')
        val text = context.assets.open("$assetRoot/$cleanPath").bufferedReader().use { it.readText() }
        sharedJson.decodeFromString(MonthDataDto.serializer(), text)
    }
}
