package com.setuphub.luzes.ui

import android.net.Uri
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.rounded.ArrowBack
import androidx.compose.material.icons.rounded.Add
import androidx.compose.material.icons.rounded.CheckCircle
import androidx.compose.material.icons.rounded.CloudDownload
import androidx.compose.material.icons.rounded.DeleteOutline
import androidx.compose.material.icons.rounded.Edit
import androidx.compose.material.icons.rounded.ErrorOutline
import androidx.compose.material.icons.rounded.Key
import androidx.compose.material.icons.rounded.NetworkCheck
import androidx.compose.material.icons.rounded.Radar
import androidx.compose.material.icons.rounded.RestartAlt
import androidx.compose.material.icons.rounded.UploadFile
import androidx.compose.material.icons.rounded.Visibility
import androidx.compose.material.icons.rounded.VisibilityOff
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.FilterChip
import androidx.compose.material3.FilterChipDefaults
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.OutlinedTextFieldDefaults
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.TopAppBar
import androidx.compose.material3.TopAppBarDefaults
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.text.input.VisualTransformation
import androidx.compose.ui.unit.dp
import com.setuphub.luzes.data.ConnectionTestResult
import com.setuphub.luzes.data.DiscoveredTuyaDevice
import com.setuphub.luzes.data.LampConfig
import com.setuphub.luzes.data.LocalStorage
import com.setuphub.luzes.data.TuyaCloudCredentials
import com.setuphub.luzes.ui.theme.SetupHubColors

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun SettingsScreen(
    uiState: MainUiState,
    onBack: () -> Unit,
    onImportDevices: (Uri) -> Unit,
    onImportScenes: (Uri) -> Unit,
    onImportTinyTuya: (Uri) -> Unit,
    onSaveCloudCredentials: (TuyaCloudCredentials) -> Unit,
    onSyncCloud: () -> Unit,
    onResetDefaultScenes: () -> Unit,
    onScanUdp: () -> Unit,
    onApplyDiscoveredIp: (String) -> Unit,
    onApplyAllDiscoveredIps: () -> Unit,
    onTestConnection: (LampConfig) -> Unit,
    onTestDraftConnection: (LampConfig, (ConnectionTestResult) -> Unit) -> Unit,
    onFindDraftIpUdp: (String, (DiscoveredTuyaDevice?) -> Unit) -> Unit,
    onSaveLamp: (LampConfig, String?) -> Unit,
    onDeleteLamp: (String) -> Unit,
) {
    var editingLamp by remember { mutableStateOf<LampConfig?>(null) }
    var editingOriginalId by remember { mutableStateOf<String?>(null) }
    var showEditorDialog by remember { mutableStateOf(false) }
    var showCloudDialog by remember { mutableStateOf(false) }
    var pendingDeleteLamp by remember { mutableStateOf<LampConfig?>(null) }

    val devicesPicker = rememberLauncherForActivityResult(
        contract = ActivityResultContracts.OpenDocument(),
    ) { uri ->
        if (uri != null) onImportDevices(uri)
    }

    val scenesPicker = rememberLauncherForActivityResult(
        contract = ActivityResultContracts.OpenDocument(),
    ) { uri ->
        if (uri != null) onImportScenes(uri)
    }

    val tinyTuyaPicker = rememberLauncherForActivityResult(
        contract = ActivityResultContracts.OpenDocument(),
    ) { uri ->
        if (uri != null) onImportTinyTuya(uri)
    }

    Scaffold(
        containerColor = SetupHubColors.Background,
        topBar = {
            TopAppBar(
                title = {
                    Text(
                        text = "Configurações",
                        style = MaterialTheme.typography.titleMedium,
                        color = SetupHubColors.TextPrimary,
                    )
                },
                navigationIcon = {
                    IconButton(onClick = onBack) {
                        Icon(
                            imageVector = Icons.AutoMirrored.Rounded.ArrowBack,
                            contentDescription = "Voltar",
                            tint = SetupHubColors.TextPrimary,
                        )
                    }
                },
                actions = {
                    TextButton(
                        onClick = {
                            editingLamp = LampConfig(deviceId = "", name = "", localKey = "")
                            editingOriginalId = null
                            showEditorDialog = true
                        },
                    ) {
                        Icon(
                            Icons.Rounded.Add,
                            contentDescription = null,
                            tint = SetupHubColors.AccentBlue,
                            modifier = Modifier.size(18.dp),
                        )
                        Spacer(modifier = Modifier.width(4.dp))
                        Text("Nova", color = SetupHubColors.AccentBlue)
                    }
                },
                colors = TopAppBarDefaults.topAppBarColors(
                    containerColor = SetupHubColors.Background,
                ),
            )
        },
    ) { innerPadding ->
        LazyColumn(
            modifier = Modifier
                .fillMaxSize()
                .padding(innerPadding),
            contentPadding = PaddingValues(horizontal = 16.dp, vertical = 12.dp),
            verticalArrangement = Arrangement.spacedBy(14.dp),
        ) {
            if (uiState.bannerMessage != null) {
                item(key = "settings_banner") {
                    val accent = if (uiState.bannerIsError) SetupHubColors.DangerRed else SetupHubColors.AccentGreen
                    Surface(
                        color = if (uiState.bannerIsError) SetupHubColors.DangerRedSoft else SetupHubColors.AccentGreenSoft,
                        shape = RoundedCornerShape(12.dp),
                        border = BorderStroke(1.dp, accent.copy(alpha = 0.45f)),
                        modifier = Modifier.fillMaxWidth(),
                    ) {
                        Text(
                            text = uiState.bannerMessage,
                            color = if (uiState.bannerIsError) SetupHubColors.DangerRedText else SetupHubColors.TextPrimary,
                            style = MaterialTheme.typography.bodySmall,
                            modifier = Modifier.padding(12.dp),
                        )
                    }
                }
            }

            // Bloco Importação SAF
            item(key = "import_section") {
                Surface(
                    color = SetupHubColors.Card,
                    shape = RoundedCornerShape(16.dp),
                    border = BorderStroke(1.dp, SetupHubColors.Border),
                    modifier = Modifier.fillMaxWidth(),
                ) {
                    Column(
                        modifier = Modifier.padding(16.dp),
                        verticalArrangement = Arrangement.spacedBy(10.dp),
                    ) {
                        Text(
                            text = "IMPORTAR CONFIGURAÇÕES",
                            style = MaterialTheme.typography.labelMedium,
                            color = SetupHubColors.TextSecondary,
                        )
                        Text(
                            text = "Importe devices.json e scenes_config.json diretamente do armazenamento do celular. As chaves ficam salvas apenas no armazenamento interno privado do app.",
                            style = MaterialTheme.typography.bodySmall,
                            color = SetupHubColors.TextSecondary,
                        )
                        Row(
                            modifier = Modifier.fillMaxWidth(),
                            horizontalArrangement = Arrangement.spacedBy(8.dp),
                        ) {
                            Button(
                                onClick = { devicesPicker.launch(arrayOf("application/json", "text/*", "*/*")) },
                                colors = ButtonDefaults.buttonColors(containerColor = SetupHubColors.AccentBlue),
                                shape = RoundedCornerShape(10.dp),
                                modifier = Modifier.weight(1f),
                            ) {
                                Icon(Icons.Rounded.UploadFile, contentDescription = null, modifier = Modifier.size(16.dp))
                                Spacer(modifier = Modifier.width(6.dp))
                                Text("devices.json", maxLines = 1)
                            }
                            OutlinedButton(
                                onClick = { scenesPicker.launch(arrayOf("application/json", "text/*", "*/*")) },
                                border = BorderStroke(1.dp, SetupHubColors.BorderStrong),
                                shape = RoundedCornerShape(10.dp),
                                modifier = Modifier.weight(1f),
                            ) {
                                Icon(
                                    Icons.Rounded.UploadFile,
                                    contentDescription = null,
                                    tint = SetupHubColors.TextPrimary,
                                    modifier = Modifier.size(16.dp),
                                )
                                Spacer(modifier = Modifier.width(6.dp))
                                Text("scenes.json", color = SetupHubColors.TextPrimary, maxLines = 1)
                            }
                        }
                        TextButton(
                            onClick = onResetDefaultScenes,
                            contentPadding = PaddingValues(horizontal = 4.dp, vertical = 2.dp),
                        ) {
                            Icon(
                                Icons.Rounded.RestartAlt,
                                contentDescription = null,
                                tint = SetupHubColors.TextSecondary,
                                modifier = Modifier.size(16.dp),
                            )
                            Spacer(modifier = Modifier.width(6.dp))
                            Text(
                                "Restaurar cenas padrão (${uiState.scenes.size} ativas)",
                                color = SetupHubColors.TextSecondary,
                                style = MaterialTheme.typography.bodySmall,
                            )
                        }
                    }
                }
            }

            // Bloco Sincronização Tuya Cloud (atualiza local_key após reset sem precisar do PC)
            item(key = "cloud_sync_section") {
                val creds = uiState.cloudCredentials
                Surface(
                    color = SetupHubColors.Card,
                    shape = RoundedCornerShape(16.dp),
                    border = BorderStroke(1.dp, SetupHubColors.Border),
                    modifier = Modifier.fillMaxWidth(),
                ) {
                    Column(
                        modifier = Modifier.padding(16.dp),
                        verticalArrangement = Arrangement.spacedBy(10.dp),
                    ) {
                        Text(
                            text = "SINCRONIZAR CHAVES (TUYA CLOUD)",
                            style = MaterialTheme.typography.labelMedium,
                            color = SetupHubColors.TextSecondary,
                        )
                        Text(
                            text = if (creds.isConfigured) {
                                "Credenciais salvas (Região: ${creds.apiRegion.uppercase()} · API Key: ${LocalStorage.maskLocalKey(creds.apiKey)}). Se uma lâmpada resetar ou trocar de IP, toque abaixo para atualizar tudo automaticamente."
                            } else {
                                "Importe o arquivo tinytuya.json uma única vez para buscar novas chaves locais na Tuya Cloud + IPs na LAN direto pelo celular, mesmo com o PC desligado."
                            },
                            style = MaterialTheme.typography.bodySmall,
                            color = SetupHubColors.TextSecondary,
                        )
                        Row(
                            modifier = Modifier.fillMaxWidth(),
                            horizontalArrangement = Arrangement.spacedBy(8.dp),
                        ) {
                            OutlinedButton(
                                onClick = { tinyTuyaPicker.launch(arrayOf("application/json", "text/*", "*/*")) },
                                enabled = !uiState.isSyncingCloud,
                                border = BorderStroke(1.dp, SetupHubColors.BorderStrong),
                                shape = RoundedCornerShape(10.dp),
                                modifier = Modifier.weight(1f),
                            ) {
                                Icon(
                                    Icons.Rounded.Key,
                                    contentDescription = null,
                                    tint = SetupHubColors.TextPrimary,
                                    modifier = Modifier.size(16.dp),
                                )
                                Spacer(modifier = Modifier.width(6.dp))
                                Text("tinytuya.json", color = SetupHubColors.TextPrimary, maxLines = 1)
                            }
                            Button(
                                onClick = onSyncCloud,
                                enabled = creds.isConfigured && !uiState.isSyncingCloud,
                                colors = ButtonDefaults.buttonColors(containerColor = SetupHubColors.AccentBlue),
                                shape = RoundedCornerShape(10.dp),
                                modifier = Modifier.weight(1f),
                            ) {
                                if (uiState.isSyncingCloud) {
                                    CircularProgressIndicator(
                                        modifier = Modifier.size(16.dp),
                                        strokeWidth = 2.dp,
                                        color = Color.White,
                                    )
                                } else {
                                    Icon(
                                        Icons.Rounded.CloudDownload,
                                        contentDescription = null,
                                        modifier = Modifier.size(16.dp),
                                    )
                                }
                                Spacer(modifier = Modifier.width(6.dp))
                                Text(
                                    if (uiState.isSyncingCloud) "Sincronizando…" else "Sincronizar",
                                    maxLines = 1,
                                )
                            }
                        }
                        TextButton(
                            onClick = { showCloudDialog = true },
                            contentPadding = PaddingValues(horizontal = 4.dp, vertical = 2.dp),
                        ) {
                            Icon(
                                Icons.Rounded.Edit,
                                contentDescription = null,
                                tint = SetupHubColors.TextSecondary,
                                modifier = Modifier.size(15.dp),
                            )
                            Spacer(modifier = Modifier.width(6.dp))
                            Text(
                                if (creds.isConfigured) "Editar credenciais Tuya Cloud" else "Inserir credenciais manualmente",
                                color = SetupHubColors.TextSecondary,
                                style = MaterialTheme.typography.bodySmall,
                            )
                        }
                    }
                }
            }

            // Bloco Descoberta UDP
            item(key = "udp_section") {
                Surface(
                    color = SetupHubColors.Card,
                    shape = RoundedCornerShape(16.dp),
                    border = BorderStroke(1.dp, SetupHubColors.Border),
                    modifier = Modifier.fillMaxWidth(),
                ) {
                    Column(
                        modifier = Modifier.padding(16.dp),
                        verticalArrangement = Arrangement.spacedBy(10.dp),
                    ) {
                        Text(
                            text = "DESCOBERTA NA REDE LOCAL (UDP 6666/6667)",
                            style = MaterialTheme.typography.labelMedium,
                            color = SetupHubColors.TextSecondary,
                        )
                        Text(
                            text = "Se o roteador mudou o IP via DHCP, use o scan UDP para atualizar automaticamente os IPs das lâmpadas conhecidas.",
                            style = MaterialTheme.typography.bodySmall,
                            color = SetupHubColors.TextSecondary,
                        )
                        OutlinedButton(
                            onClick = onScanUdp,
                            enabled = !uiState.isScanningUdp,
                            border = BorderStroke(1.dp, SetupHubColors.AccentGreen.copy(alpha = 0.5f)),
                            shape = RoundedCornerShape(10.dp),
                            modifier = Modifier.fillMaxWidth(),
                        ) {
                            if (uiState.isScanningUdp) {
                                CircularProgressIndicator(
                                    modifier = Modifier.size(16.dp),
                                    strokeWidth = 2.dp,
                                    color = SetupHubColors.AccentGreen,
                                )
                            } else {
                                Icon(
                                    Icons.Rounded.Radar,
                                    contentDescription = null,
                                    tint = SetupHubColors.AccentGreen,
                                    modifier = Modifier.size(17.dp),
                                )
                            }
                            Spacer(modifier = Modifier.width(8.dp))
                            Text(
                                if (uiState.isScanningUdp) "Escutando broadcasts UDP…" else "Descobrir IPs na LAN",
                                color = SetupHubColors.AccentGreen,
                            )
                        }

                        if (uiState.pendingIpUpdates.isNotEmpty()) {
                            Spacer(modifier = Modifier.height(4.dp))
                            Row(
                                modifier = Modifier.fillMaxWidth(),
                                verticalAlignment = Alignment.CenterVertically,
                                horizontalArrangement = Arrangement.SpaceBetween,
                            ) {
                                Text(
                                    text = "Novos IPs detectados (${uiState.pendingIpUpdates.size}):",
                                    style = MaterialTheme.typography.bodySmall,
                                    fontWeight = FontWeight.SemiBold,
                                    color = SetupHubColors.AccentAmber,
                                )
                                if (uiState.pendingIpUpdates.size > 1) {
                                    TextButton(onClick = onApplyAllDiscoveredIps) {
                                        Text("Aplicar todos", color = SetupHubColors.AccentGreen)
                                    }
                                }
                            }
                            uiState.pendingIpUpdates.forEach { (devId, match) ->
                                val currentLamp = uiState.lamps.firstOrNull { it.config.deviceId == devId }?.config
                                if (currentLamp != null) {
                                    PendingIpUpdateRow(
                                        lamp = currentLamp,
                                        discovered = match,
                                        onApply = { onApplyDiscoveredIp(devId) },
                                    )
                                }
                            }
                        }

                        if (uiState.discoveredDevices.isNotEmpty()) {
                            val knownIds = uiState.lamps.map { it.config.deviceId }.toSet()
                            val unknown = uiState.discoveredDevices.filter { it.deviceId !in knownIds }
                            if (unknown.isNotEmpty()) {
                                Spacer(modifier = Modifier.height(2.dp))
                                Text(
                                    text = "Dispositivos novos na rede:",
                                    style = MaterialTheme.typography.bodySmall,
                                    color = SetupHubColors.TextPrimary,
                                )
                                unknown.forEach { dev ->
                                    DiscoveredDeviceRow(
                                        device = dev,
                                        onAdd = {
                                            editingLamp = LampConfig(
                                                deviceId = dev.deviceId,
                                                name = "Lâmpada ${dev.deviceId.takeLast(4)}",
                                                localKey = "",
                                                ipAddress = dev.ipAddress,
                                                version = dev.version,
                                                mac = dev.mac,
                                            )
                                            editingOriginalId = null
                                            showEditorDialog = true
                                        },
                                    )
                                }
                            }
                        }
                    }
                }
            }

            // Lista de lâmpadas configuradas
            item(key = "lamps_section_header") {
                Text(
                    text = "LÂMPADAS CONFIGURADAS (${uiState.lamps.size})",
                    style = MaterialTheme.typography.labelMedium,
                    color = SetupHubColors.TextSecondary,
                    modifier = Modifier.padding(start = 2.dp),
                )
            }

            if (uiState.lamps.isEmpty()) {
                item(key = "no_lamps_settings") {
                    Surface(
                        color = SetupHubColors.Card,
                        shape = RoundedCornerShape(14.dp),
                        border = BorderStroke(1.dp, SetupHubColors.Border),
                        modifier = Modifier.fillMaxWidth(),
                    ) {
                        Text(
                            text = "Nenhuma lâmpada cadastrada. Importe o devices.json acima ou toque em '+ Nova'.",
                            style = MaterialTheme.typography.bodySmall,
                            color = SetupHubColors.TextSecondary,
                            modifier = Modifier.padding(16.dp),
                        )
                    }
                }
            } else {
                items(uiState.lamps, key = { it.config.deviceId }) { lamp ->
                    SettingsLampCard(
                        lamp = lamp.config,
                        isTesting = lamp.config.deviceId in uiState.testingDeviceIds,
                        testResult = uiState.connectionTests[lamp.config.deviceId],
                        onTest = { onTestConnection(lamp.config) },
                        onEdit = {
                            editingLamp = lamp.config
                            editingOriginalId = lamp.config.deviceId
                            showEditorDialog = true
                        },
                        onDelete = { pendingDeleteLamp = lamp.config },
                    )
                }
            }

            item { Spacer(modifier = Modifier.height(24.dp)) }
        }
    }

    if (showCloudDialog) {
        CloudCredentialsDialog(
            initial = uiState.cloudCredentials,
            onDismiss = { showCloudDialog = false },
            onConfirm = { updated ->
                onSaveCloudCredentials(updated)
                showCloudDialog = false
            },
        )
    }

    if (showEditorDialog && editingLamp != null) {
        LampEditorDialog(
            initial = editingLamp!!,
            isNew = editingOriginalId == null,
            onTestDraft = onTestDraftConnection,
            onLookupUdp = onFindDraftIpUdp,
            onDismiss = { showEditorDialog = false },
            onConfirm = { updated ->
                onSaveLamp(updated, editingOriginalId)
                showEditorDialog = false
            },
        )
    }

    if (pendingDeleteLamp != null) {
        val target = pendingDeleteLamp!!
        AlertDialog(
            onDismissRequest = { pendingDeleteLamp = null },
            containerColor = SetupHubColors.Card,
            title = { Text("Remover lâmpada?", color = SetupHubColors.TextPrimary) },
            text = {
                Text(
                    "Deseja remover '${target.name}' (${target.deviceId}) do aplicativo?",
                    color = SetupHubColors.TextSecondary,
                )
            },
            confirmButton = {
                TextButton(
                    onClick = {
                        onDeleteLamp(target.deviceId)
                        pendingDeleteLamp = null
                    },
                ) {
                    Text("Remover", color = SetupHubColors.DangerRed)
                }
            },
            dismissButton = {
                TextButton(onClick = { pendingDeleteLamp = null }) {
                    Text("Cancelar", color = SetupHubColors.TextSecondary)
                }
            },
        )
    }
}

@Composable
private fun PendingIpUpdateRow(
    lamp: LampConfig,
    discovered: DiscoveredTuyaDevice,
    onApply: () -> Unit,
) {
    Surface(
        color = SetupHubColors.AccentAmberSoft,
        shape = RoundedCornerShape(10.dp),
        border = BorderStroke(1.dp, SetupHubColors.AccentAmber.copy(alpha = 0.45f)),
        modifier = Modifier.fillMaxWidth(),
    ) {
        Row(
            modifier = Modifier.padding(horizontal = 12.dp, vertical = 8.dp),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.SpaceBetween,
        ) {
            Column(modifier = Modifier.weight(1f)) {
                Text(
                    text = lamp.name,
                    style = MaterialTheme.typography.titleSmall,
                    color = SetupHubColors.TextPrimary,
                )
                Text(
                    text = "${lamp.ipAddress.ifBlank { "sem IP" }} → ${discovered.ipAddress} (v${discovered.version})",
                    style = MaterialTheme.typography.bodySmall,
                    fontFamily = FontFamily.Monospace,
                    color = SetupHubColors.TextSecondary,
                )
            }
            TextButton(onClick = onApply) {
                Text("Aplicar IP", color = SetupHubColors.AccentGreen, fontWeight = FontWeight.SemiBold)
            }
        }
    }
}

@Composable
private fun DiscoveredDeviceRow(
    device: DiscoveredTuyaDevice,
    onAdd: () -> Unit,
) {
    Surface(
        color = SetupHubColors.Muted,
        shape = RoundedCornerShape(10.dp),
        border = BorderStroke(1.dp, SetupHubColors.Border),
        modifier = Modifier.fillMaxWidth(),
    ) {
        Row(
            modifier = Modifier.padding(horizontal = 12.dp, vertical = 8.dp),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.SpaceBetween,
        ) {
            Column(modifier = Modifier.weight(1f)) {
                Text(
                    text = device.ipAddress,
                    style = MaterialTheme.typography.titleSmall,
                    fontFamily = FontFamily.Monospace,
                    color = SetupHubColors.TextPrimary,
                )
                Text(
                    text = "${device.deviceId} · v${device.version}",
                    style = MaterialTheme.typography.bodySmall,
                    fontFamily = FontFamily.Monospace,
                    color = SetupHubColors.TextSecondary,
                )
            }
            TextButton(onClick = onAdd) {
                Text("Adicionar", color = SetupHubColors.AccentBlue)
            }
        }
    }
}

@Composable
private fun SettingsLampCard(
    lamp: LampConfig,
    isTesting: Boolean,
    testResult: ConnectionTestResult?,
    onTest: () -> Unit,
    onEdit: () -> Unit,
    onDelete: () -> Unit,
) {
    Surface(
        color = SetupHubColors.Card,
        shape = RoundedCornerShape(16.dp),
        border = BorderStroke(1.dp, SetupHubColors.Border),
        modifier = Modifier.fillMaxWidth(),
    ) {
        Column(
            modifier = Modifier.padding(16.dp),
            verticalArrangement = Arrangement.spacedBy(8.dp),
        ) {
            Row(
                modifier = Modifier.fillMaxWidth(),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.SpaceBetween,
            ) {
                Text(
                    text = lamp.name,
                    style = MaterialTheme.typography.titleMedium,
                    color = SetupHubColors.TextPrimary,
                    modifier = Modifier.weight(1f),
                )
                Row {
                    IconButton(onClick = onEdit, modifier = Modifier.size(34.dp)) {
                        Icon(
                            Icons.Rounded.Edit,
                            contentDescription = "Editar",
                            tint = SetupHubColors.TextSecondary,
                            modifier = Modifier.size(18.dp),
                        )
                    }
                    IconButton(onClick = onDelete, modifier = Modifier.size(34.dp)) {
                        Icon(
                            Icons.Rounded.DeleteOutline,
                            contentDescription = "Remover",
                            tint = SetupHubColors.DangerRed,
                            modifier = Modifier.size(18.dp),
                        )
                    }
                }
            }

            MetaLine("ID", lamp.deviceId)
            MetaLine("IP", lamp.ipAddress.ifBlank { "Não definido" })
            MetaLine("Protocolo", "v${lamp.version} · Tipo ${lamp.normalizedBulbType}")
            MetaLine("Local Key", LocalStorage.maskLocalKey(lamp.localKey))

            if (testResult != null) {
                val color = if (testResult.success) SetupHubColors.AccentGreen else SetupHubColors.DangerRedText
                Row(
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(6.dp),
                ) {
                    Icon(
                        imageVector = if (testResult.success) Icons.Rounded.CheckCircle else Icons.Rounded.ErrorOutline,
                        contentDescription = null,
                        tint = color,
                        modifier = Modifier.size(15.dp),
                    )
                    Text(
                        text = testResult.message,
                        style = MaterialTheme.typography.bodySmall,
                        color = color,
                    )
                }
            }

            OutlinedButton(
                onClick = onTest,
                enabled = !isTesting,
                border = BorderStroke(1.dp, SetupHubColors.AccentBlue.copy(alpha = 0.5f)),
                shape = RoundedCornerShape(10.dp),
                modifier = Modifier.fillMaxWidth(),
            ) {
                if (isTesting) {
                    CircularProgressIndicator(
                        modifier = Modifier.size(15.dp),
                        strokeWidth = 2.dp,
                        color = SetupHubColors.AccentBlue,
                    )
                } else {
                    Icon(
                        Icons.Rounded.NetworkCheck,
                        contentDescription = null,
                        tint = SetupHubColors.AccentBlue,
                        modifier = Modifier.size(17.dp),
                    )
                }
                Spacer(modifier = Modifier.width(8.dp))
                Text(
                    if (isTesting) "Testando TCP 6668…" else "Testar conexão TCP (6668)",
                    color = SetupHubColors.AccentBlue,
                )
            }
        }
    }
}

@Composable
private fun MetaLine(label: String, value: String) {
    Row(
        modifier = Modifier.fillMaxWidth(),
        horizontalArrangement = Arrangement.SpaceBetween,
    ) {
        Text(label, style = MaterialTheme.typography.bodySmall, color = SetupHubColors.TextSecondary)
        Text(
            value,
            style = MaterialTheme.typography.bodySmall,
            fontFamily = FontFamily.Monospace,
            color = SetupHubColors.TextPrimary,
        )
    }
}

@Composable
private fun LampEditorDialog(
    initial: LampConfig,
    isNew: Boolean,
    onTestDraft: (LampConfig, (ConnectionTestResult) -> Unit) -> Unit,
    onLookupUdp: (String, (DiscoveredTuyaDevice?) -> Unit) -> Unit,
    onDismiss: () -> Unit,
    onConfirm: (LampConfig) -> Unit,
) {
    var name by remember { mutableStateOf(initial.name) }
    var deviceId by remember { mutableStateOf(initial.deviceId) }
    var ipAddress by remember { mutableStateOf(initial.ipAddress) }
    var localKey by remember { mutableStateOf(initial.localKey) }
    var version by remember { mutableStateOf(initial.version.ifBlank { "3.3" }) }
    var bulbType by remember { mutableStateOf(initial.normalizedBulbType) }
    var showKey by remember { mutableStateOf(false) }
    var isTestingDraft by remember { mutableStateOf(false) }
    var isLookingUpUdp by remember { mutableStateOf(false) }
    var draftFeedback by remember { mutableStateOf<Pair<Boolean, String>?>(null) }

    val textColors = OutlinedTextFieldDefaults.colors(
        focusedBorderColor = SetupHubColors.AccentBlue,
        unfocusedBorderColor = SetupHubColors.BorderStrong,
        focusedTextColor = SetupHubColors.TextPrimary,
        unfocusedTextColor = SetupHubColors.TextPrimary,
        focusedLabelColor = SetupHubColors.AccentBlue,
        unfocusedLabelColor = SetupHubColors.TextSecondary,
    )

    AlertDialog(
        onDismissRequest = onDismiss,
        containerColor = SetupHubColors.Card,
        title = {
            Text(
                text = if (isNew) "Adicionar Lâmpada" else "Editar Lâmpada",
                color = SetupHubColors.TextPrimary,
                fontWeight = FontWeight.Bold,
            )
        },
        text = {
            Column(
                modifier = Modifier.verticalScroll(rememberScrollState()),
                verticalArrangement = Arrangement.spacedBy(10.dp),
            ) {
                OutlinedTextField(
                    value = name,
                    onValueChange = { name = it },
                    label = { Text("Nome") },
                    singleLine = true,
                    colors = textColors,
                    modifier = Modifier.fillMaxWidth(),
                )
                OutlinedTextField(
                    value = deviceId,
                    onValueChange = { deviceId = it },
                    label = { Text("Device ID") },
                    singleLine = true,
                    colors = textColors,
                    modifier = Modifier.fillMaxWidth(),
                )
                OutlinedTextField(
                    value = ipAddress,
                    onValueChange = { ipAddress = it },
                    label = { Text("IP local (ex: 192.168.1.50)") },
                    singleLine = true,
                    trailingIcon = {
                        IconButton(
                            enabled = !isLookingUpUdp,
                            onClick = {
                                isLookingUpUdp = true
                                draftFeedback = null
                                onLookupUdp(deviceId) { match ->
                                    isLookingUpUdp = false
                                    if (match != null) {
                                        ipAddress = match.ipAddress
                                        if (deviceId.isBlank()) deviceId = match.deviceId
                                        if (match.version.isNotBlank()) version = match.version
                                        draftFeedback = true to "Encontrado via UDP: ${match.ipAddress} (v${match.version})"
                                    } else {
                                        draftFeedback = false to "Nenhum dispositivo encontrado via UDP (6666/6667)."
                                    }
                                }
                            },
                        ) {
                            if (isLookingUpUdp) {
                                CircularProgressIndicator(
                                    modifier = Modifier.size(16.dp),
                                    strokeWidth = 2.dp,
                                    color = SetupHubColors.AccentGreen,
                                )
                            } else {
                                Icon(
                                    imageVector = Icons.Rounded.Radar,
                                    contentDescription = "Buscar IP via UDP",
                                    tint = SetupHubColors.AccentGreen,
                                )
                            }
                        }
                    },
                    colors = textColors,
                    modifier = Modifier.fillMaxWidth(),
                )
                OutlinedTextField(
                    value = localKey,
                    onValueChange = { localKey = it },
                    label = { Text("Local Key (16 caracteres)") },
                    singleLine = true,
                    visualTransformation = if (showKey) VisualTransformation.None else PasswordVisualTransformation(),
                    trailingIcon = {
                        IconButton(onClick = { showKey = !showKey }) {
                            Icon(
                                imageVector = if (showKey) Icons.Rounded.VisibilityOff else Icons.Rounded.Visibility,
                                contentDescription = "Mostrar/Ocultar chave",
                                tint = SetupHubColors.TextSecondary,
                            )
                        }
                    },
                    colors = textColors,
                    modifier = Modifier.fillMaxWidth(),
                )

                Text("Versão do Protocolo Tuya", style = MaterialTheme.typography.bodySmall, color = SetupHubColors.TextSecondary)
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    listOf("3.3", "3.4", "3.5").forEach { v ->
                        FilterChip(
                            selected = version == v,
                            onClick = { version = v },
                            label = { Text("v$v") },
                            colors = FilterChipDefaults.filterChipColors(
                                selectedContainerColor = SetupHubColors.AccentBlueSoft,
                                selectedLabelColor = Color.White,
                                containerColor = SetupHubColors.Muted,
                                labelColor = SetupHubColors.TextSecondary,
                            ),
                        )
                    }
                }

                Text("Tipo de Lâmpada (DPs)", style = MaterialTheme.typography.bodySmall, color = SetupHubColors.TextSecondary)
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    listOf("B" to "B (20-25)", "A" to "A (1-5)", "C" to "C (Branca)").forEach { (type, lbl) ->
                        FilterChip(
                            selected = bulbType == type,
                            onClick = { bulbType = type },
                            label = { Text(lbl) },
                            colors = FilterChipDefaults.filterChipColors(
                                selectedContainerColor = SetupHubColors.AccentGreenSoft,
                                selectedLabelColor = Color.White,
                                containerColor = SetupHubColors.Muted,
                                labelColor = SetupHubColors.TextSecondary,
                            ),
                        )
                    }
                }

                OutlinedButton(
                    onClick = {
                        isTestingDraft = true
                        draftFeedback = null
                        val draft = initial.copy(
                            name = name.trim().ifBlank { "Lâmpada" },
                            deviceId = deviceId.trim(),
                            ipAddress = ipAddress.trim(),
                            localKey = localKey.trim(),
                            version = version,
                            bulbType = bulbType,
                        )
                        onTestDraft(draft) { res ->
                            isTestingDraft = false
                            draftFeedback = res.success to res.message
                        }
                    },
                    enabled = !isTestingDraft && deviceId.isNotBlank() && localKey.isNotBlank() && ipAddress.isNotBlank(),
                    border = BorderStroke(1.dp, SetupHubColors.AccentBlue.copy(alpha = 0.55f)),
                    shape = RoundedCornerShape(10.dp),
                    modifier = Modifier.fillMaxWidth(),
                ) {
                    if (isTestingDraft) {
                        CircularProgressIndicator(
                            modifier = Modifier.size(15.dp),
                            strokeWidth = 2.dp,
                            color = SetupHubColors.AccentBlue,
                        )
                    } else {
                        Icon(
                            Icons.Rounded.NetworkCheck,
                            contentDescription = null,
                            tint = SetupHubColors.AccentBlue,
                            modifier = Modifier.size(16.dp),
                        )
                    }
                    Spacer(modifier = Modifier.width(6.dp))
                    Text(
                        if (isTestingDraft) "Testando TCP 6668…" else "Testar antes de salvar (TCP 6668)",
                        color = SetupHubColors.AccentBlue,
                    )
                }

                if (draftFeedback != null) {
                    val (ok, msg) = draftFeedback!!
                    val color = if (ok) SetupHubColors.AccentGreen else SetupHubColors.DangerRedText
                    Row(
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.spacedBy(6.dp),
                    ) {
                        Icon(
                            imageVector = if (ok) Icons.Rounded.CheckCircle else Icons.Rounded.ErrorOutline,
                            contentDescription = null,
                            tint = color,
                            modifier = Modifier.size(15.dp),
                        )
                        Text(msg, style = MaterialTheme.typography.bodySmall, color = color)
                    }
                }
            }
        },
        confirmButton = {
            Button(
                onClick = {
                    onConfirm(
                        initial.copy(
                            name = name.trim(),
                            deviceId = deviceId.trim(),
                            ipAddress = ipAddress.trim(),
                            localKey = localKey.trim(),
                            version = version,
                            bulbType = bulbType,
                        ),
                    )
                },
                enabled = deviceId.isNotBlank() && localKey.isNotBlank(),
                colors = ButtonDefaults.buttonColors(containerColor = SetupHubColors.AccentBlue),
            ) {
                Text("Salvar")
            }
        },
        dismissButton = {
            TextButton(onClick = onDismiss) {
                Text("Cancelar", color = SetupHubColors.TextSecondary)
            }
        },
    )
}

@Composable
private fun CloudCredentialsDialog(
    initial: TuyaCloudCredentials,
    onDismiss: () -> Unit,
    onConfirm: (TuyaCloudCredentials) -> Unit,
) {
    var apiRegion by remember { mutableStateOf(initial.apiRegion.ifBlank { "us" }) }
    var apiKey by remember { mutableStateOf(initial.apiKey) }
    var apiSecret by remember { mutableStateOf(initial.apiSecret) }
    var apiDeviceId by remember { mutableStateOf(initial.apiDeviceId) }
    var showSecret by remember { mutableStateOf(false) }

    val textColors = OutlinedTextFieldDefaults.colors(
        focusedBorderColor = SetupHubColors.AccentBlue,
        unfocusedBorderColor = SetupHubColors.BorderStrong,
        focusedTextColor = SetupHubColors.TextPrimary,
        unfocusedTextColor = SetupHubColors.TextPrimary,
        focusedLabelColor = SetupHubColors.AccentBlue,
        unfocusedLabelColor = SetupHubColors.TextSecondary,
    )

    AlertDialog(
        onDismissRequest = onDismiss,
        containerColor = SetupHubColors.Card,
        title = {
            Text(
                text = "Credenciais Tuya Cloud",
                color = SetupHubColors.TextPrimary,
                fontWeight = FontWeight.Bold,
            )
        },
        text = {
            Column(
                modifier = Modifier.verticalScroll(rememberScrollState()),
                verticalArrangement = Arrangement.spacedBy(10.dp),
            ) {
                Text("Região", style = MaterialTheme.typography.bodySmall, color = SetupHubColors.TextSecondary)
                Row(
                    modifier = Modifier.horizontalScroll(rememberScrollState()),
                    horizontalArrangement = Arrangement.spacedBy(6.dp),
                ) {
                    listOf("us", "eu", "cn", "in", "sg").forEach { region ->
                        FilterChip(
                            selected = apiRegion.equals(region, ignoreCase = true),
                            onClick = { apiRegion = region },
                            label = { Text(region.uppercase()) },
                            colors = FilterChipDefaults.filterChipColors(
                                selectedContainerColor = SetupHubColors.AccentBlueSoft,
                                selectedLabelColor = Color.White,
                                containerColor = SetupHubColors.Muted,
                                labelColor = SetupHubColors.TextSecondary,
                            ),
                        )
                    }
                }
                OutlinedTextField(
                    value = apiKey,
                    onValueChange = { apiKey = it },
                    label = { Text("API Key (Access ID)") },
                    singleLine = true,
                    colors = textColors,
                    modifier = Modifier.fillMaxWidth(),
                )
                OutlinedTextField(
                    value = apiSecret,
                    onValueChange = { apiSecret = it },
                    label = { Text("API Secret (Access Secret)") },
                    singleLine = true,
                    visualTransformation = if (showSecret) VisualTransformation.None else PasswordVisualTransformation(),
                    trailingIcon = {
                        IconButton(onClick = { showSecret = !showSecret }) {
                            Icon(
                                imageVector = if (showSecret) Icons.Rounded.VisibilityOff else Icons.Rounded.Visibility,
                                contentDescription = if (showSecret) "Ocultar" else "Mostrar",
                                tint = SetupHubColors.TextSecondary,
                            )
                        }
                    },
                    colors = textColors,
                    modifier = Modifier.fillMaxWidth(),
                )
                OutlinedTextField(
                    value = apiDeviceId,
                    onValueChange = { apiDeviceId = it },
                    label = { Text("Device ID de referência (opcional)") },
                    singleLine = true,
                    colors = textColors,
                    modifier = Modifier.fillMaxWidth(),
                )
            }
        },
        confirmButton = {
            Button(
                onClick = {
                    onConfirm(
                        TuyaCloudCredentials(
                            apiRegion = apiRegion.trim().lowercase().ifBlank { "us" },
                            apiKey = apiKey.trim(),
                            apiSecret = apiSecret.trim(),
                            apiDeviceId = apiDeviceId.trim(),
                        ),
                    )
                },
                enabled = apiKey.isNotBlank() && apiSecret.isNotBlank(),
                colors = ButtonDefaults.buttonColors(containerColor = SetupHubColors.AccentBlue),
            ) {
                Text("Salvar")
            }
        },
        dismissButton = {
            TextButton(onClick = onDismiss) {
                Text("Cancelar", color = SetupHubColors.TextSecondary)
            }
        },
    )
}
