package org.androidvirtualmachine.ui.screens

import android.Manifest
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.material3.FilterChip
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.key
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import org.androidvirtualmachine.domain.HardwareMode
import org.androidvirtualmachine.domain.HardwareSettings
import org.androidvirtualmachine.domain.HardwareSource

@Composable
internal fun SlotHardwareSettings(id: String) {
    val context = LocalContext.current
    Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
        Text("Virtual hardware", style = MaterialTheme.typography.titleMedium)
        Text(
            "Host shares real data or allows short vibrations only while viewing this slot. Requires a compatible guest ROM.",
            style = MaterialTheme.typography.bodySmall,
        )
        for (source in HardwareSource.entries) {
            key(id, source) {
                var selected by remember { mutableStateOf(HardwareSettings.read(context, id, source)) }
                var denied by remember { mutableStateOf(false) }
                fun select(mode: HardwareMode) {
                    HardwareSettings.write(context, id, source, mode)
                    selected = mode
                    denied = false
                }

                val location = source == HardwareSource.LOCATION
                val permission = rememberLauncherForActivityResult(ActivityResultContracts.RequestMultiplePermissions()) {
                    if (HardwareSettings.canLocate(context)) select(HardwareMode.HOST) else denied = true
                }
                Text(source.name.lowercase().replaceFirstChar { it.uppercase() })
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    for (mode in HardwareMode.entries) {
                        if (source == HardwareSource.VIBRATION && mode == HardwareMode.SIMULATED) continue
                        FilterChip(
                            selected = selected == mode,
                            onClick = {
                                if (location && mode == HardwareMode.HOST && !HardwareSettings.canLocate(context)) {
                                    val coarse = Manifest.permission.ACCESS_COARSE_LOCATION
                                    permission.launch(arrayOf(coarse, Manifest.permission.ACCESS_FINE_LOCATION))
                                } else {
                                    select(mode)
                                }
                            },
                            label = { Text(mode.name.lowercase().replaceFirstChar { it.uppercase() }) },
                        )
                    }
                }
                if (denied || (location && selected == HardwareMode.HOST && !HardwareSettings.canLocate(context))) {
                    Text("Location permission required. Tap Host to request access.", style = MaterialTheme.typography.bodySmall)
                }
            }
        }
    }
}
