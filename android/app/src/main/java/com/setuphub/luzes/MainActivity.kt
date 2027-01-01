package com.setuphub.luzes

import android.graphics.Color
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.SystemBarStyle
import androidx.activity.compose.BackHandler
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.lifecycle.viewmodel.compose.viewModel
import com.setuphub.luzes.ui.HomeScreen
import com.setuphub.luzes.ui.MainViewModel
import com.setuphub.luzes.ui.SettingsScreen
import com.setuphub.luzes.ui.theme.SetupHubTheme

class MainActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        enableEdgeToEdge(
            statusBarStyle = SystemBarStyle.dark(Color.TRANSPARENT),
            navigationBarStyle = SystemBarStyle.dark(Color.TRANSPARENT),
        )
        setContent {
            SetupHubTheme {
                val vm: MainViewModel = viewModel()
                val uiState by vm.uiState.collectAsState()
                var showSettings by rememberSaveable { mutableStateOf(false) }

                if (showSettings) {
                    BackHandler { showSettings = false }
                    SettingsScreen(
                        uiState = uiState,
                        onBack = { showSettings = false },
                        onImportDevices = vm::importDevicesFromUri,
                        onImportScenes = vm::importScenesFromUri,
                        onImportTinyTuya = vm::importTinyTuyaFromUri,
                        onSaveCloudCredentials = vm::saveCloudCredentials,
                        onSyncCloud = vm::syncCloudKeysAndIps,
                        onResetDefaultScenes = vm::resetScenesToDefault,
                        onScanUdp = vm::scanUdpAndRefreshIps,
                        onApplyDiscoveredIp = vm::applyDiscoveredIp,
                        onApplyAllDiscoveredIps = vm::applyAllDiscoveredIps,
                        onTestConnection = vm::testLampConnection,
                        onTestDraftConnection = vm::testDraftConnection,
                        onFindDraftIpUdp = vm::findDeviceIpViaUdp,
                        onSaveLamp = vm::upsertLamp,
                        onDeleteLamp = vm::deleteLamp,
                    )
                } else {
                    HomeScreen(
                        uiState = uiState,
                        onOpenSettings = { showSettings = true },
                        onRefreshLamps = vm::refreshAllLamps,
                        onScanUdp = vm::scanUdpAndRefreshIps,
                        onSyncCloud = vm::syncCloudKeysAndIps,
                        onTurnOffAll = vm::turnOffAll,
                        onApplyScene = vm::applyScene,
                        onSaveScene = vm::upsertScene,
                        onDeleteScene = vm::deleteScene,
                        onToggleLamp = vm::toggleLampPower,
                        onSetWhite = vm::setLampWhite,
                        onSetColor = vm::setLampColor,
                        onSetDynamicScene = vm::setLampDynamicScene,
                        onSetBrightness = vm::setLampBrightness,
                        onDismissBanner = vm::clearBanner,
                    )
                }
            }
        }
    }
}
