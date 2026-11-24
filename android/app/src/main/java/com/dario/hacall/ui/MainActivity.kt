package com.dario.hacall.ui

import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import com.dario.hacall.ui.navigation.NavGraph
import com.dario.hacall.ui.theme.HACallTheme

class MainActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContent {
            HACallTheme {
                NavGraph()
            }
        }
    }
}
