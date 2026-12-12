package com.oversold.screener

import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.lifecycle.viewmodel.compose.viewModel
import com.oversold.screener.ui.ScreenerScreen
import com.oversold.screener.ui.ScreenerViewModel
import com.oversold.screener.ui.theme.OversoldScreenerTheme

class MainActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        enableEdgeToEdge()

        val app = application as ScreenerApp
        val factory = ScreenerViewModel.Factory(app.repository)

        setContent {
            OversoldScreenerTheme {
                val vm: ScreenerViewModel = viewModel(factory = factory)
                ScreenerScreen(viewModel = vm)
            }
        }
    }
}
