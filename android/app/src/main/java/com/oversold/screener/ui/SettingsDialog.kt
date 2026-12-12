package com.oversold.screener.ui

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import com.oversold.screener.data.local.AppSettings

@Composable
fun DataSourceSettingsDialog(
    settings: AppSettings,
    cachedDayCount: Int,
    oldestDate: String,
    latestDate: String,
    onSaveUrl: (String) -> Unit,
    onForceFullSync: () -> Unit,
    onDismiss: () -> Unit,
) {
    var urlInput by remember(settings.dataSourceUrl) {
        mutableStateOf(settings.dataSourceUrl)
    }

    AlertDialog(
        onDismissRequest = onDismiss,
        title = { Text("数据源与本地缓存") },
        text = {
            Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
                Text(
                    text = "填入 GitHub Pages 发布的静态数据目录（含 manifest.json）。留空则使用内置近 1 年演示数据。",
                    style = MaterialTheme.typography.bodySmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                )

                OutlinedTextField(
                    value = urlInput,
                    onValueChange = { urlInput = it },
                    label = { Text("静态数据 Base URL") },
                    placeholder = { Text("https://<user>.github.io/<repo>/data") },
                    singleLine = true,
                    modifier = Modifier.fillMaxWidth(),
                )

                Spacer(modifier = Modifier.height(2.dp))
                Text(
                    text = "当前模式：${settings.activeSourceLabel}",
                    style = MaterialTheme.typography.bodySmall,
                )
                if (cachedDayCount > 0) {
                    Text(
                        text = "本地缓存：$oldestDate ~ $latestDate（共 $cachedDayCount 个交易日）",
                        style = MaterialTheme.typography.bodySmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                    )
                }
                if (settings.lastSyncedAt.isNotEmpty()) {
                    Text(
                        text = "上次同步：${settings.lastSyncedAt}",
                        style = MaterialTheme.typography.bodySmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                    )
                }

                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    TextButton(onClick = { urlInput = "" }) {
                        Text("恢复演示数据")
                    }
                    TextButton(
                        onClick = {
                            onForceFullSync()
                            onDismiss()
                        },
                    ) {
                        Text("全量重拉近1年")
                    }
                }
            }
        },
        confirmButton = {
            TextButton(
                onClick = {
                    onSaveUrl(urlInput)
                    onDismiss()
                },
            ) {
                Text("保存并同步")
            }
        },
        dismissButton = {
            TextButton(onClick = onDismiss) {
                Text("取消")
            }
        },
    )
}
