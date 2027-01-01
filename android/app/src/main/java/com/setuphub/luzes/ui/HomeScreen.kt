package com.setuphub.luzes.ui

import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.Add
import androidx.compose.material.icons.rounded.AutoAwesome
import androidx.compose.material.icons.rounded.CloudDownload
import androidx.compose.material.icons.rounded.DarkMode
import androidx.compose.material.icons.rounded.DeleteOutline
import androidx.compose.material.icons.rounded.Edit
import androidx.compose.material.icons.rounded.Lightbulb
import androidx.compose.material.icons.rounded.Movie
import androidx.compose.material.icons.rounded.Palette
import androidx.compose.material.icons.rounded.PowerSettingsNew
import androidx.compose.material.icons.rounded.Radar
import androidx.compose.material.icons.rounded.Refresh
import androidx.compose.material.icons.rounded.Settings
import androidx.compose.material.icons.rounded.SportsEsports
import androidx.compose.material.icons.rounded.UploadFile
import androidx.compose.material.icons.rounded.WarningAmber
import androidx.compose.material.icons.rounded.WbSunny
import androidx.compose.material.icons.rounded.WifiOff
import androidx.compose.material.icons.rounded.Work
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.OutlinedTextFieldDefaults
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Slider
import androidx.compose.material3.SliderDefaults
import androidx.compose.material3.Surface
import androidx.compose.material3.Switch
import androidx.compose.material3.SwitchDefaults
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableFloatStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.setuphub.luzes.data.LampAction
import com.setuphub.luzes.data.LampUiModel
import com.setuphub.luzes.data.LightingScene
import com.setuphub.luzes.data.NativeDynamicScene
import com.setuphub.luzes.tuya.TuyaProtocol
import com.setuphub.luzes.ui.theme.SetupHubColors
import com.setuphub.luzes.ui.theme.parseAccentColor
import kotlin.math.roundToInt

private val COLOR_SWATCHES = listOf(
    "#ff3b30",
    "#ff8c2b",
    "#ffd43b",
    "#34d399",
    "#00d4ff",
    "#3291ff",
    "#8b5cf6",
    "#ff2d95",
)

private val SCENE_ACCENTS = listOf(
    "#3291ff",
    "#f59e0b",
    "#34d399",
    "#a855f7",
    "#ef4444",
    "#ec4899",
)

private val SCENE_ICONS = listOf(
    "sparkles" to "RGB",
    "briefcase" to "Foco",
    "moon" to "Noite",
    "movie" to "Filme",
    "gamepad" to "Jogo",
    "sun" to "Dia",
)

@Composable
fun HomeScreen(
    uiState: MainUiState,
    onOpenSettings: () -> Unit,
    onRefreshLamps: () -> Unit,
    onScanUdp: () -> Unit,
    onSyncCloud: () -> Unit,
    onTurnOffAll: () -> Unit,
    onApplyScene: (LightingScene) -> Unit,
    onSaveScene: (LightingScene, String?) -> Unit,
    onDeleteScene: (String) -> Unit,
    onToggleLamp: (String, Boolean) -> Unit,
    onSetWhite: (String, Int, Int, Long) -> Unit,
    onSetColor: (String, String, Int?, Long) -> Unit,
    onSetDynamicScene: (String, String, Int, Int, Long) -> Unit,
    onSetBrightness: (String, Int, Long) -> Unit,
    onDismissBanner: () -> Unit,
) {
    val onlineCount = uiState.lamps.count { it.state.online == true }
    val totalCount = uiState.lamps.size
    var editingScene by remember { mutableStateOf<LightingScene?>(null) }
    var editingOriginalSceneId by remember { mutableStateOf<String?>(null) }
    var showSceneDialog by remember { mutableStateOf(false) }
    var pendingDeleteScene by remember { mutableStateOf<LightingScene?>(null) }

    Scaffold(
        containerColor = SetupHubColors.Background,
        topBar = {
            HomeTopBar(
                onlineCount = onlineCount,
                totalCount = totalCount,
                isRefreshing = uiState.isRefreshing,
                isScanningUdp = uiState.isScanningUdp,
                showCloudSync = uiState.cloudCredentials.isConfigured,
                isSyncingCloud = uiState.isSyncingCloud,
                onRefresh = onRefreshLamps,
                onScanUdp = onScanUdp,
                onSyncCloud = onSyncCloud,
                onOpenSettings = onOpenSettings,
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
            if (!uiState.isWifiConnected) {
                item(key = "wifi_warning") {
                    StatusAlertCard(
                        icon = Icons.Rounded.WifiOff,
                        title = "Sem Wi-Fi local",
                        message = "Conecte o celular à mesma rede Wi-Fi das lâmpadas para o controle Tuya LAN funcionar.",
                        accent = SetupHubColors.AccentAmber,
                    )
                }
            }

            if (uiState.bannerMessage != null) {
                item(key = "banner") {
                    val accent = if (uiState.bannerIsError) SetupHubColors.DangerRed else SetupHubColors.AccentGreen
                    Surface(
                        color = if (uiState.bannerIsError) SetupHubColors.DangerRedSoft else SetupHubColors.AccentGreenSoft,
                        shape = RoundedCornerShape(12.dp),
                        border = BorderStroke(1.dp, accent.copy(alpha = 0.45f)),
                        modifier = Modifier
                            .fillMaxWidth()
                            .clickable { onDismissBanner() },
                    ) {
                        Row(
                            modifier = Modifier.padding(horizontal = 14.dp, vertical = 10.dp),
                            verticalAlignment = Alignment.CenterVertically,
                        ) {
                            Text(
                                text = uiState.bannerMessage,
                                color = if (uiState.bannerIsError) SetupHubColors.DangerRedText else SetupHubColors.TextPrimary,
                                style = MaterialTheme.typography.bodySmall,
                                modifier = Modifier.weight(1f),
                            )
                            Text(
                                text = "OK",
                                color = accent,
                                style = MaterialTheme.typography.labelMedium,
                                modifier = Modifier.padding(start = 10.dp),
                            )
                        }
                    }
                }
            }

            // Botão mestre Apagar Todas
            item(key = "master_off") {
                MasterOffButton(
                    isBusy = uiState.isMasterOffBusy,
                    enabled = uiState.lamps.isNotEmpty(),
                    onClick = onTurnOffAll,
                )
            }

            // Seção Cenas Rápidas
            item(key = "scenes_header") {
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.SpaceBetween,
                ) {
                    SectionLabel("CENAS RÁPIDAS")
                    TextButton(
                        onClick = {
                            editingScene = LightingScene(
                                id = "",
                                name = "",
                                description = "",
                                icon = "sparkles",
                                accentHex = "#3291ff",
                                action = LampAction(
                                    power = true,
                                    mode = "white",
                                    brightness = 750,
                                    colourTemp = 500,
                                ),
                            )
                            editingOriginalSceneId = null
                            showSceneDialog = true
                        },
                        contentPadding = PaddingValues(horizontal = 8.dp, vertical = 2.dp),
                    ) {
                        Icon(
                            imageVector = Icons.Rounded.Add,
                            contentDescription = null,
                            tint = SetupHubColors.AccentBlue,
                            modifier = Modifier.size(16.dp),
                        )
                        Spacer(modifier = Modifier.width(4.dp))
                        Text(
                            text = "Nova Cena",
                            color = SetupHubColors.AccentBlue,
                            style = MaterialTheme.typography.labelMedium,
                        )
                    }
                }
            }

            item(key = "scenes_grid") {
                val visibleScenes = uiState.scenes.filterNot { it.isMasterOff }
                if (visibleScenes.isEmpty()) {
                    EmptyCard(
                        text = "Nenhuma cena cadastrada. Toque em '+ Nova Cena' ou importe scenes_config.json em Configurações.",
                    )
                } else {
                    ScenesGrid(
                        scenes = visibleScenes,
                        activeSceneId = uiState.activeSceneId,
                        onSelect = onApplyScene,
                        onEdit = { scene ->
                            editingScene = scene
                            editingOriginalSceneId = scene.id
                            showSceneDialog = true
                        },
                    )
                }
            }

            // Seção Lâmpadas Individuais
            item(key = "lamps_header") {
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.SpaceBetween,
                ) {
                    SectionLabel("LÂMPADAS SMART ($totalCount)")
                    if (totalCount > 0) {
                        Text(
                            text = if (onlineCount > 0) "$onlineCount online" else "Toque para sincronizar",
                            style = MaterialTheme.typography.bodySmall,
                            color = if (onlineCount > 0) SetupHubColors.AccentGreen else SetupHubColors.TextSecondary,
                        )
                    }
                }
            }

            if (uiState.lamps.isEmpty()) {
                item(key = "lamps_empty") {
                    EmptyLampsOnboardingCard(onOpenSettings = onOpenSettings)
                }
            } else {
                items(uiState.lamps, key = { it.config.deviceId }) { lamp ->
                    LampControlCard(
                        lamp = lamp,
                        onTogglePower = { on -> onToggleLamp(lamp.config.deviceId, on) },
                        onSetWhite = { bri, temp, debounce ->
                            onSetWhite(lamp.config.deviceId, bri, temp, debounce)
                        },
                        onSetColor = { hex, bri, debounce ->
                            onSetColor(lamp.config.deviceId, hex, bri, debounce)
                        },
                        onSetDynamicScene = { key, spd, bri, debounce ->
                            onSetDynamicScene(lamp.config.deviceId, key, spd, bri, debounce)
                        },
                        onSetBrightness = { bri, debounce ->
                            onSetBrightness(lamp.config.deviceId, bri, debounce)
                        },
                    )
                }
            }

            item(key = "bottom_spacer") {
                Spacer(modifier = Modifier.height(20.dp))
            }
        }
    }

    if (showSceneDialog && editingScene != null) {
        SceneEditorDialog(
            initial = editingScene!!,
            isNew = editingOriginalSceneId == null,
            onDismiss = { showSceneDialog = false },
            onSave = { updated ->
                onSaveScene(updated, editingOriginalSceneId)
                showSceneDialog = false
            },
            onRequestDelete = {
                showSceneDialog = false
                pendingDeleteScene = editingScene
            },
        )
    }

    if (pendingDeleteScene != null) {
        val target = pendingDeleteScene!!
        AlertDialog(
            onDismissRequest = { pendingDeleteScene = null },
            containerColor = SetupHubColors.Card,
            title = { Text("Excluir cena?", color = SetupHubColors.TextPrimary) },
            text = {
                Text(
                    "Deseja excluir a cena '${target.name}'?",
                    color = SetupHubColors.TextSecondary,
                )
            },
            confirmButton = {
                TextButton(
                    onClick = {
                        onDeleteScene(target.id)
                        pendingDeleteScene = null
                    },
                ) {
                    Text("Excluir", color = SetupHubColors.DangerRed)
                }
            },
            dismissButton = {
                TextButton(onClick = { pendingDeleteScene = null }) {
                    Text("Cancelar", color = SetupHubColors.TextSecondary)
                }
            },
        )
    }
}

@Composable
private fun HomeTopBar(
    onlineCount: Int,
    totalCount: Int,
    isRefreshing: Boolean,
    isScanningUdp: Boolean,
    showCloudSync: Boolean,
    isSyncingCloud: Boolean,
    onRefresh: () -> Unit,
    onScanUdp: () -> Unit,
    onSyncCloud: () -> Unit,
    onOpenSettings: () -> Unit,
) {
    Surface(
        color = SetupHubColors.Background,
        modifier = Modifier.fillMaxWidth(),
    ) {
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .statusBarsPadding()
                .padding(horizontal = 16.dp, vertical = 12.dp),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.SpaceBetween,
        ) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Box(
                    modifier = Modifier
                        .size(38.dp)
                        .clip(RoundedCornerShape(10.dp))
                        .background(SetupHubColors.Card)
                        .border(1.dp, SetupHubColors.BorderStrong, RoundedCornerShape(10.dp)),
                    contentAlignment = Alignment.Center,
                ) {
                    Icon(
                        imageVector = Icons.Rounded.Lightbulb,
                        contentDescription = null,
                        tint = SetupHubColors.AccentBlue,
                        modifier = Modifier.size(21.dp),
                    )
                }
                Spacer(modifier = Modifier.width(10.dp))
                Column {
                    Text(
                        text = "Setup Hub Luzes",
                        style = MaterialTheme.typography.titleMedium,
                        color = SetupHubColors.TextPrimary,
                    )
                    Text(
                        text = if (totalCount > 0) {
                            "$onlineCount/$totalCount online · Tuya LAN"
                        } else {
                            "Tuya LAN · Controle Local"
                        },
                        style = MaterialTheme.typography.bodySmall,
                        color = SetupHubColors.TextSecondary,
                    )
                }
            }

            Row(
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(6.dp),
            ) {
                if (showCloudSync) {
                    TopIconButton(
                        icon = Icons.Rounded.CloudDownload,
                        contentDescription = "Sincronizar chaves Tuya Cloud",
                        isBusy = isSyncingCloud,
                        onClick = onSyncCloud,
                    )
                }
                TopIconButton(
                    icon = Icons.Rounded.Radar,
                    contentDescription = "Descobrir IPs na LAN",
                    isBusy = isScanningUdp,
                    onClick = onScanUdp,
                )
                TopIconButton(
                    icon = Icons.Rounded.Refresh,
                    contentDescription = "Atualizar status",
                    isBusy = isRefreshing,
                    onClick = onRefresh,
                )
                TopIconButton(
                    icon = Icons.Rounded.Settings,
                    contentDescription = "Configurações",
                    isBusy = false,
                    onClick = onOpenSettings,
                )
            }
        }
    }
}

@Composable
private fun TopIconButton(
    icon: ImageVector,
    contentDescription: String,
    isBusy: Boolean,
    onClick: () -> Unit,
) {
    Surface(
        color = SetupHubColors.Card,
        shape = RoundedCornerShape(10.dp),
        border = BorderStroke(1.dp, SetupHubColors.Border),
        modifier = Modifier.size(38.dp),
    ) {
        IconButton(onClick = onClick, enabled = !isBusy) {
            if (isBusy) {
                CircularProgressIndicator(
                    modifier = Modifier.size(16.dp),
                    strokeWidth = 2.dp,
                    color = SetupHubColors.AccentBlue,
                )
            } else {
                Icon(
                    imageVector = icon,
                    contentDescription = contentDescription,
                    tint = SetupHubColors.TextPrimary,
                    modifier = Modifier.size(19.dp),
                )
            }
        }
    }
}

@Composable
private fun MasterOffButton(
    isBusy: Boolean,
    enabled: Boolean,
    onClick: () -> Unit,
) {
    Surface(
        shape = RoundedCornerShape(14.dp),
        border = BorderStroke(1.dp, SetupHubColors.DangerRed.copy(alpha = if (enabled) 0.5f else 0.22f)),
        color = Color.Transparent,
        modifier = Modifier
            .fillMaxWidth()
            .clip(RoundedCornerShape(14.dp))
            .background(
                Brush.horizontalGradient(
                    colors = listOf(
                        Color(0x3DEF4444),
                        Color(0x28B91C1C),
                    ),
                ),
            )
            .clickable(enabled = enabled && !isBusy, onClick = onClick),
    ) {
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .padding(horizontal = 18.dp, vertical = 16.dp),
            horizontalArrangement = Arrangement.Center,
            verticalAlignment = Alignment.CenterVertically,
        ) {
            if (isBusy) {
                CircularProgressIndicator(
                    modifier = Modifier.size(18.dp),
                    strokeWidth = 2.dp,
                    color = SetupHubColors.DangerRedText,
                )
            } else {
                Icon(
                    imageVector = Icons.Rounded.PowerSettingsNew,
                    contentDescription = null,
                    tint = SetupHubColors.DangerRedText,
                    modifier = Modifier.size(20.dp),
                )
            }
            Spacer(modifier = Modifier.width(10.dp))
            Text(
                text = "Apagar Todas",
                color = SetupHubColors.DangerRedText.copy(alpha = if (enabled) 1f else 0.5f),
                fontSize = 16.sp,
                fontWeight = FontWeight.Bold,
            )
        }
    }
}

@Composable
private fun ScenesGrid(
    scenes: List<LightingScene>,
    activeSceneId: String?,
    onSelect: (LightingScene) -> Unit,
    onEdit: (LightingScene) -> Unit,
) {
    val rows = scenes.chunked(2)
    Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
        rows.forEach { pair ->
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.spacedBy(10.dp),
            ) {
                pair.forEach { scene ->
                    SceneCard(
                        scene = scene,
                        isActive = activeSceneId == scene.id,
                        onClick = { onSelect(scene) },
                        onEdit = { onEdit(scene) },
                        modifier = Modifier.weight(1f),
                    )
                }
                if (pair.size == 1) {
                    Spacer(modifier = Modifier.weight(1f))
                }
            }
        }
    }
}

@Composable
private fun SceneCard(
    scene: LightingScene,
    isActive: Boolean,
    onClick: () -> Unit,
    onEdit: () -> Unit,
    modifier: Modifier = Modifier,
) {
    val accent = parseAccentColor(scene.accentHex)
    Surface(
        color = if (isActive) accent.copy(alpha = 0.14f) else SetupHubColors.Card,
        shape = RoundedCornerShape(14.dp),
        border = BorderStroke(
            width = if (isActive) 1.5.dp else 1.dp,
            color = if (isActive) accent else SetupHubColors.Border,
        ),
        modifier = modifier.clickable(onClick = onClick),
    ) {
        Column(
            modifier = Modifier.padding(14.dp),
            verticalArrangement = Arrangement.spacedBy(8.dp),
        ) {
            Row(
                modifier = Modifier.fillMaxWidth(),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.SpaceBetween,
            ) {
                Box(
                    modifier = Modifier
                        .size(34.dp)
                        .clip(RoundedCornerShape(9.dp))
                        .background(SetupHubColors.Muted)
                        .border(1.dp, SetupHubColors.Border, RoundedCornerShape(9.dp)),
                    contentAlignment = Alignment.Center,
                ) {
                    Icon(
                        imageVector = sceneIconFor(scene.icon),
                        contentDescription = null,
                        tint = accent,
                        modifier = Modifier.size(18.dp),
                    )
                }
                Box(
                    modifier = Modifier
                        .size(28.dp)
                        .clip(RoundedCornerShape(8.dp))
                        .background(SetupHubColors.Muted.copy(alpha = 0.7f))
                        .clickable(onClick = onEdit),
                    contentAlignment = Alignment.Center,
                ) {
                    Icon(
                        imageVector = Icons.Rounded.Edit,
                        contentDescription = "Editar cena ${scene.name}",
                        tint = SetupHubColors.TextSecondary,
                        modifier = Modifier.size(14.dp),
                    )
                }
            }
            Text(
                text = scene.name,
                style = MaterialTheme.typography.titleSmall,
                color = SetupHubColors.TextPrimary,
                maxLines = 2,
                overflow = TextOverflow.Ellipsis,
            )
            if (scene.description.isNotBlank()) {
                Text(
                    text = scene.description,
                    style = MaterialTheme.typography.bodySmall,
                    color = SetupHubColors.TextSecondary,
                    maxLines = 2,
                    overflow = TextOverflow.Ellipsis,
                )
            }
        }
    }
}

@Composable
private fun SceneEditorDialog(
    initial: LightingScene,
    isNew: Boolean,
    onDismiss: () -> Unit,
    onSave: (LightingScene) -> Unit,
    onRequestDelete: () -> Unit,
) {
    val initAct = initial.action
    val initModeKey = when (initAct.mode?.lowercase()) {
        "colour", "color", "rgb" -> "colour"
        "scene", "slide" -> "scene"
        else -> {
            val t = initAct.colourTemp ?: 500
            when {
                t < 350 -> "white_warm"
                t > 650 -> "white_cool"
                else -> "white_neutral"
            }
        }
    }

    var name by remember { mutableStateOf(initial.name) }
    var description by remember { mutableStateOf(initial.description) }
    var iconKey by remember { mutableStateOf(initial.icon.ifBlank { "sparkles" }) }
    var accentHex by remember { mutableStateOf(initial.accentHex.ifBlank { "#3291ff" }) }
    var powerOn by remember { mutableStateOf(initAct.power != false) }
    var modeKey by remember { mutableStateOf(initModeKey) }
    var brightness by remember { mutableFloatStateOf((initAct.brightness ?: 750).coerceIn(10, 1000).toFloat()) }
    var colorHex by remember { mutableStateOf(initAct.color ?: "#3291ff") }
    var dynamicScene by remember { mutableStateOf(initAct.scene ?: "slide") }
    var slideSpeed by remember { mutableFloatStateOf((initAct.speed ?: 75).coerceIn(10, 100).toFloat()) }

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
            Row(
                modifier = Modifier.fillMaxWidth(),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.SpaceBetween,
            ) {
                Text(
                    text = if (isNew) "Criar Nova Cena" else "Editar Cena",
                    color = SetupHubColors.TextPrimary,
                    fontWeight = FontWeight.Bold,
                )
                if (!isNew) {
                    IconButton(onClick = onRequestDelete, modifier = Modifier.size(32.dp)) {
                        Icon(
                            imageVector = Icons.Rounded.DeleteOutline,
                            contentDescription = "Excluir cena",
                            tint = SetupHubColors.DangerRed,
                            modifier = Modifier.size(20.dp),
                        )
                    }
                }
            }
        },
        text = {
            Column(
                modifier = Modifier.verticalScroll(rememberScrollState()),
                verticalArrangement = Arrangement.spacedBy(12.dp),
            ) {
                OutlinedTextField(
                    value = name,
                    onValueChange = { name = it },
                    label = { Text("Nome da cena") },
                    placeholder = { Text("Ex.: Leitura / Cinema") },
                    singleLine = true,
                    colors = textColors,
                    modifier = Modifier.fillMaxWidth(),
                )
                OutlinedTextField(
                    value = description,
                    onValueChange = { description = it },
                    label = { Text("Descrição (opcional)") },
                    singleLine = true,
                    colors = textColors,
                    modifier = Modifier.fillMaxWidth(),
                )

                Text("Ícone", style = MaterialTheme.typography.bodySmall, color = SetupHubColors.TextSecondary)
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.spacedBy(6.dp),
                ) {
                    SCENE_ICONS.forEach { (key, _) ->
                        val selected = iconKey == key
                        Box(
                            modifier = Modifier
                                .weight(1f)
                                .height(36.dp)
                                .clip(RoundedCornerShape(9.dp))
                                .background(if (selected) parseAccentColor(accentHex).copy(alpha = 0.22f) else SetupHubColors.Muted)
                                .border(
                                    width = 1.dp,
                                    color = if (selected) parseAccentColor(accentHex) else SetupHubColors.Border,
                                    shape = RoundedCornerShape(9.dp),
                                )
                                .clickable { iconKey = key },
                            contentAlignment = Alignment.Center,
                        ) {
                            Icon(
                                imageVector = sceneIconFor(key),
                                contentDescription = key,
                                tint = if (selected) Color.White else SetupHubColors.TextSecondary,
                                modifier = Modifier.size(17.dp),
                            )
                        }
                    }
                }

                Text("Cor de destaque", style = MaterialTheme.typography.bodySmall, color = SetupHubColors.TextSecondary)
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.SpaceBetween,
                ) {
                    SCENE_ACCENTS.forEach { hex ->
                        val selected = accentHex.equals(hex, ignoreCase = true)
                        Box(
                            modifier = Modifier
                                .size(30.dp)
                                .clip(CircleShape)
                                .background(parseAccentColor(hex))
                                .border(
                                    width = if (selected) 2.5.dp else 1.dp,
                                    color = if (selected) Color.White else SetupHubColors.BorderStrong,
                                    shape = CircleShape,
                                )
                                .clickable { accentHex = hex },
                        )
                    }
                }

                Row(
                    modifier = Modifier.fillMaxWidth(),
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.SpaceBetween,
                ) {
                    Text(
                        text = "Ligar lâmpadas",
                        style = MaterialTheme.typography.titleSmall,
                        color = SetupHubColors.TextPrimary,
                    )
                    Switch(
                        checked = powerOn,
                        onCheckedChange = { powerOn = it },
                        colors = SwitchDefaults.colors(
                            checkedThumbColor = Color.White,
                            checkedTrackColor = SetupHubColors.AccentBlue,
                            uncheckedThumbColor = SetupHubColors.TextSecondary,
                            uncheckedTrackColor = SetupHubColors.Muted,
                        ),
                    )
                }

                if (powerOn) {
                    Text("Modo de iluminação", style = MaterialTheme.typography.bodySmall, color = SetupHubColors.TextSecondary)
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.spacedBy(6.dp),
                    ) {
                        ModeChip("Quente", modeKey == "white_warm", SetupHubColors.AccentAmber, Modifier.weight(1f)) {
                            modeKey = "white_warm"
                        }
                        ModeChip("Neutro", modeKey == "white_neutral", SetupHubColors.TextPrimary, Modifier.weight(1f)) {
                            modeKey = "white_neutral"
                        }
                        ModeChip("Frio", modeKey == "white_cool", SetupHubColors.AccentBlue, Modifier.weight(1f)) {
                            modeKey = "white_cool"
                        }
                    }
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.spacedBy(6.dp),
                    ) {
                        ModeChip("Cor RGB", modeKey == "colour", SetupHubColors.AccentGreen, Modifier.weight(1f)) {
                            modeKey = "colour"
                        }
                        ModeChip("Dinâmico", modeKey == "scene", SetupHubColors.AccentPurple, Modifier.weight(1f)) {
                            modeKey = "scene"
                        }
                    }

                    val briPct = ((brightness / 1000f) * 100f).roundToInt().coerceIn(1, 100)
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.SpaceBetween,
                    ) {
                        Text("Brilho", style = MaterialTheme.typography.bodySmall, color = SetupHubColors.TextSecondary)
                        Text("$briPct%", style = MaterialTheme.typography.bodySmall, fontFamily = FontFamily.Monospace, color = SetupHubColors.TextPrimary)
                    }
                    Slider(
                        value = brightness,
                        onValueChange = { brightness = it },
                        valueRange = 10f..1000f,
                        colors = SliderDefaults.colors(
                            thumbColor = Color.White,
                            activeTrackColor = SetupHubColors.AccentBlue,
                            inactiveTrackColor = SetupHubColors.Muted,
                        ),
                    )

                    if (modeKey == "colour") {
                        Row(
                            modifier = Modifier.fillMaxWidth(),
                            horizontalArrangement = Arrangement.SpaceBetween,
                        ) {
                            Text("Cor RGB", style = MaterialTheme.typography.bodySmall, color = SetupHubColors.TextSecondary)
                            Text(colorHex.uppercase(), style = MaterialTheme.typography.bodySmall, fontFamily = FontFamily.Monospace, color = SetupHubColors.TextPrimary)
                        }
                        Row(
                            modifier = Modifier.fillMaxWidth(),
                            horizontalArrangement = Arrangement.SpaceBetween,
                        ) {
                            COLOR_SWATCHES.forEach { hex ->
                                val selected = colorHex.equals(hex, ignoreCase = true)
                                Box(
                                    modifier = Modifier
                                        .size(28.dp)
                                        .clip(CircleShape)
                                        .background(parseAccentColor(hex))
                                        .border(
                                            width = if (selected) 2.5.dp else 1.dp,
                                            color = if (selected) Color.White else SetupHubColors.BorderStrong,
                                            shape = CircleShape,
                                        )
                                        .clickable { colorHex = hex },
                                )
                            }
                        }
                    }

                    if (modeKey == "scene") {
                        Text("Efeito dinâmico", style = MaterialTheme.typography.bodySmall, color = SetupHubColors.TextSecondary)
                        Row(
                            modifier = Modifier.fillMaxWidth(),
                            horizontalArrangement = Arrangement.spacedBy(6.dp),
                        ) {
                            NativeDynamicScene.entries.forEach { dyn ->
                                ModeChip(
                                    label = when (dyn) {
                                        NativeDynamicScene.SLIDE -> "Slide"
                                        NativeDynamicScene.OCEAN -> "Oceano"
                                        NativeDynamicScene.SUNSET -> "Pôr Sol"
                                        NativeDynamicScene.NEON -> "Neon"
                                    },
                                    selected = dynamicScene == dyn.key,
                                    accent = SetupHubColors.AccentPurple,
                                    modifier = Modifier.weight(1f),
                                    onClick = { dynamicScene = dyn.key },
                                )
                            }
                        }
                        Row(
                            modifier = Modifier.fillMaxWidth(),
                            horizontalArrangement = Arrangement.SpaceBetween,
                        ) {
                            Text("Velocidade", style = MaterialTheme.typography.bodySmall, color = SetupHubColors.TextSecondary)
                            Text("${slideSpeed.roundToInt()}%", style = MaterialTheme.typography.bodySmall, fontFamily = FontFamily.Monospace, color = SetupHubColors.TextPrimary)
                        }
                        Slider(
                            value = slideSpeed,
                            onValueChange = { slideSpeed = it },
                            valueRange = 10f..100f,
                            colors = SliderDefaults.colors(
                                thumbColor = Color.White,
                                activeTrackColor = SetupHubColors.AccentPurple,
                                inactiveTrackColor = SetupHubColors.Muted,
                            ),
                        )
                    }
                }
            }
        },
        confirmButton = {
            Button(
                onClick = {
                    val briInt = brightness.roundToInt().coerceIn(10, 1000)
                    val builtAction = if (!powerOn) {
                        LampAction(power = false)
                    } else {
                        when (modeKey) {
                            "white_warm" -> LampAction(power = true, mode = "white", brightness = briInt, colourTemp = 100)
                            "white_cool" -> LampAction(power = true, mode = "white", brightness = briInt, colourTemp = 900)
                            "white_neutral" -> LampAction(power = true, mode = "white", brightness = briInt, colourTemp = 500)
                            "colour" -> LampAction(power = true, mode = "colour", color = colorHex, brightness = briInt)
                            else -> LampAction(
                                power = true,
                                mode = "scene",
                                scene = dynamicScene,
                                speed = slideSpeed.roundToInt().coerceIn(10, 100),
                                brightness = briInt,
                            )
                        }
                    }
                    onSave(
                        initial.copy(
                            name = name.trim(),
                            description = description.trim(),
                            icon = iconKey,
                            accentHex = accentHex,
                            action = builtAction,
                        ),
                    )
                },
                enabled = name.isNotBlank(),
                colors = ButtonDefaults.buttonColors(containerColor = SetupHubColors.AccentBlue),
            ) {
                Text(if (isNew) "Criar Cena" else "Salvar")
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
private fun LampControlCard(
    lamp: LampUiModel,
    onTogglePower: (Boolean) -> Unit,
    onSetWhite: (Int, Int, Long) -> Unit,
    onSetColor: (String, Int?, Long) -> Unit,
    onSetDynamicScene: (String, Int, Int, Long) -> Unit,
    onSetBrightness: (Int, Long) -> Unit,
) {
    val st = lamp.state
    val cfg = lamp.config
    val isOn = st.power
    val brightPct = ((st.brightness / 1000f) * 100f).roundToInt().coerceIn(1, 100)
    val tempPct = ((st.colourTemp / 1000f) * 100f).roundToInt().coerceIn(0, 100)

    val isWarm = isOn && st.mode == "white" && st.colourTemp < 450
    val isCool = isOn && st.mode == "white" && st.colourTemp >= 450
    val isRgb = isOn && st.mode == "colour"
    val isDynamic = isOn && st.mode == "scene"

    Surface(
        color = SetupHubColors.Card,
        shape = RoundedCornerShape(16.dp),
        border = BorderStroke(
            width = 1.dp,
            color = if (st.online == false) SetupHubColors.DangerRed.copy(alpha = 0.4f) else SetupHubColors.Border,
        ),
        modifier = Modifier.fillMaxWidth(),
    ) {
        Column(
            modifier = Modifier.padding(16.dp),
            verticalArrangement = Arrangement.spacedBy(14.dp),
        ) {
            // Cabeçalho da lâmpada
            Row(
                modifier = Modifier.fillMaxWidth(),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.SpaceBetween,
            ) {
                Column(modifier = Modifier.weight(1f)) {
                    Row(
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.spacedBy(8.dp),
                    ) {
                        Text(
                            text = cfg.name,
                            style = MaterialTheme.typography.titleMedium,
                            color = SetupHubColors.TextPrimary,
                            maxLines = 1,
                            overflow = TextOverflow.Ellipsis,
                        )
                        OnlineBadge(online = st.online, isBusy = st.isBusy)
                    }
                    Spacer(modifier = Modifier.height(2.dp))
                    Text(
                        text = "${cfg.ipAddress.ifBlank { "IP não definido" }} · v${cfg.version} · Tipo ${cfg.normalizedBulbType}",
                        style = MaterialTheme.typography.bodySmall,
                        fontFamily = FontFamily.Monospace,
                        color = SetupHubColors.TextSecondary,
                    )
                    if (!st.lastError.isNullOrBlank()) {
                        Spacer(modifier = Modifier.height(4.dp))
                        Text(
                            text = st.lastError,
                            style = MaterialTheme.typography.bodySmall,
                            color = SetupHubColors.DangerRedText,
                        )
                    }
                }

                Switch(
                    checked = isOn,
                    onCheckedChange = { onTogglePower(it) },
                    colors = SwitchDefaults.colors(
                        checkedThumbColor = Color.White,
                        checkedTrackColor = SetupHubColors.AccentBlue,
                        uncheckedThumbColor = SetupHubColors.TextSecondary,
                        uncheckedTrackColor = SetupHubColors.Muted,
                        uncheckedBorderColor = SetupHubColors.BorderStrong,
                    ),
                )
            }

            // Botões de modo rápido
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.spacedBy(8.dp),
            ) {
                ModeChip(
                    label = "Quente",
                    selected = isWarm,
                    accent = SetupHubColors.AccentAmber,
                    modifier = Modifier.weight(1f),
                    onClick = { onSetWhite(st.brightness.coerceAtLeast(200), 100, 0L) },
                )
                ModeChip(
                    label = "Frio",
                    selected = isCool,
                    accent = SetupHubColors.AccentBlue,
                    modifier = Modifier.weight(1f),
                    onClick = { onSetWhite(st.brightness.coerceAtLeast(500), 950, 0L) },
                )
                if (cfg.normalizedBulbType != "C") {
                    ModeChip(
                        label = "RGB",
                        selected = isRgb,
                        accent = SetupHubColors.AccentGreen,
                        modifier = Modifier.weight(1f),
                        onClick = { onSetColor(st.colorHex, st.brightness, 0L) },
                    )
                    ModeChip(
                        label = "Dinâmico",
                        selected = isDynamic,
                        accent = SetupHubColors.AccentPurple,
                        modifier = Modifier.weight(1f),
                        onClick = { onSetDynamicScene(st.dynamicScene, st.slideSpeed, st.brightness, 0L) },
                    )
                }
            }

            // Slider de Brilho
            Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.SpaceBetween,
                ) {
                    Text("Brilho", style = MaterialTheme.typography.bodySmall, color = SetupHubColors.TextSecondary)
                    Text(
                        "$brightPct%",
                        style = MaterialTheme.typography.bodySmall,
                        fontWeight = FontWeight.SemiBold,
                        fontFamily = FontFamily.Monospace,
                        color = SetupHubColors.TextPrimary,
                    )
                }
                Slider(
                    value = st.brightness.toFloat(),
                    onValueChange = { value ->
                        onSetBrightness(value.roundToInt().coerceIn(10, 1000), 160L)
                    },
                    onValueChangeFinished = {
                        onSetBrightness(st.brightness, 0L)
                    },
                    valueRange = 10f..1000f,
                    colors = SliderDefaults.colors(
                        thumbColor = Color.White,
                        activeTrackColor = SetupHubColors.AccentBlue,
                        inactiveTrackColor = SetupHubColors.Muted,
                    ),
                )
            }

            // Controles contextuais conforme o modo ativo
            if (st.mode == "white" && cfg.normalizedBulbType != "C") {
                Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.SpaceBetween,
                    ) {
                        Text("Temperatura (Quente ↔ Frio)", style = MaterialTheme.typography.bodySmall, color = SetupHubColors.TextSecondary)
                        Text(
                            "$tempPct%",
                            style = MaterialTheme.typography.bodySmall,
                            fontWeight = FontWeight.SemiBold,
                            fontFamily = FontFamily.Monospace,
                            color = SetupHubColors.TextPrimary,
                        )
                    }
                    Slider(
                        value = st.colourTemp.toFloat(),
                        onValueChange = { value ->
                            onSetWhite(st.brightness, value.roundToInt().coerceIn(0, 1000), 160L)
                        },
                        onValueChangeFinished = {
                            onSetWhite(st.brightness, st.colourTemp, 0L)
                        },
                        valueRange = 0f..1000f,
                        colors = SliderDefaults.colors(
                            thumbColor = Color.White,
                            activeTrackColor = SetupHubColors.AccentAmber,
                            inactiveTrackColor = SetupHubColors.Muted,
                        ),
                    )
                }
            }

            if (st.mode == "colour" && cfg.normalizedBulbType != "C") {
                val (curR, curG, curB) = runCatching { TuyaProtocol.parseColorRgb(st.colorHex) }
                    .getOrDefault(Triple(50, 145, 255))
                val (curHue, _, _) = TuyaProtocol.rgbToHsv(curR, curG, curB)
                val hueDeg = (curHue * 360.0).toFloat()

                Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.SpaceBetween,
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                            Icon(
                                imageVector = Icons.Rounded.Palette,
                                contentDescription = null,
                                tint = SetupHubColors.TextSecondary,
                                modifier = Modifier.size(15.dp),
                            )
                            Text("Cores RGB", style = MaterialTheme.typography.bodySmall, color = SetupHubColors.TextSecondary)
                        }
                        Text(
                            st.colorHex.uppercase(),
                            style = MaterialTheme.typography.bodySmall,
                            fontFamily = FontFamily.Monospace,
                            color = SetupHubColors.TextPrimary,
                        )
                    }

                    // Swatches rápidos
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.SpaceBetween,
                    ) {
                        COLOR_SWATCHES.forEach { hex ->
                            val swatchColor = parseAccentColor(hex)
                            val selected = st.colorHex.equals(hex, ignoreCase = true)
                            Box(
                                modifier = Modifier
                                    .size(32.dp)
                                    .clip(CircleShape)
                                    .background(swatchColor)
                                    .border(
                                        width = if (selected) 2.5.dp else 1.dp,
                                        color = if (selected) Color.White else SetupHubColors.BorderStrong,
                                        shape = CircleShape,
                                    )
                                    .clickable { onSetColor(hex, st.brightness, 0L) },
                            )
                        }
                    }

                    // Slider de matiz livre (0..360°)
                    Column(verticalArrangement = Arrangement.spacedBy(2.dp)) {
                        Text(
                            "Matiz livre (${hueDeg.roundToInt()}°)",
                            style = MaterialTheme.typography.bodySmall,
                            color = SetupHubColors.TextSecondary,
                        )
                        Slider(
                            value = hueDeg,
                            onValueChange = { deg ->
                                val (r, g, b) = TuyaProtocol.hsvToRgb(deg / 360.0, 1.0, 1.0)
                                val hex = "#%02x%02x%02x".format(r, g, b)
                                onSetColor(hex, st.brightness, 150L)
                            },
                            valueRange = 0f..359f,
                            colors = SliderDefaults.colors(
                                thumbColor = parseAccentColor(st.colorHex),
                                activeTrackColor = parseAccentColor(st.colorHex),
                                inactiveTrackColor = SetupHubColors.Muted,
                            ),
                        )
                    }
                }
            }

            if (st.mode == "scene" && cfg.normalizedBulbType != "C") {
                Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
                    Text("Modo Dinâmico Nativo", style = MaterialTheme.typography.bodySmall, color = SetupHubColors.TextSecondary)
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.spacedBy(8.dp),
                    ) {
                        NativeDynamicScene.entries.forEach { dyn ->
                            ModeChip(
                                label = when (dyn) {
                                    NativeDynamicScene.SLIDE -> "Slide"
                                    NativeDynamicScene.OCEAN -> "Oceano"
                                    NativeDynamicScene.SUNSET -> "Pôr do Sol"
                                    NativeDynamicScene.NEON -> "Neon"
                                },
                                selected = st.dynamicScene == dyn.key,
                                accent = SetupHubColors.AccentPurple,
                                modifier = Modifier.weight(1f),
                                onClick = { onSetDynamicScene(dyn.key, st.slideSpeed, st.brightness, 0L) },
                            )
                        }
                    }

                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.SpaceBetween,
                    ) {
                        Text("Velocidade", style = MaterialTheme.typography.bodySmall, color = SetupHubColors.TextSecondary)
                        Text(
                            "${st.slideSpeed}%",
                            style = MaterialTheme.typography.bodySmall,
                            fontFamily = FontFamily.Monospace,
                            color = SetupHubColors.TextPrimary,
                        )
                    }
                    Slider(
                        value = st.slideSpeed.toFloat(),
                        onValueChange = { spd ->
                            onSetDynamicScene(st.dynamicScene, spd.roundToInt().coerceIn(10, 100), st.brightness, 180L)
                        },
                        valueRange = 10f..100f,
                        colors = SliderDefaults.colors(
                            thumbColor = Color.White,
                            activeTrackColor = SetupHubColors.AccentPurple,
                            inactiveTrackColor = SetupHubColors.Muted,
                        ),
                    )
                }
            }
        }
    }
}

@Composable
private fun OnlineBadge(online: Boolean?, isBusy: Boolean) {
    val (bg, fg, label) = when {
        isBusy -> Triple(SetupHubColors.AccentBlueSoft, SetupHubColors.AccentBlue, "Enviando")
        online == true -> Triple(SetupHubColors.AccentGreenSoft, SetupHubColors.AccentGreen, "Online")
        online == false -> Triple(SetupHubColors.DangerRedSoft, SetupHubColors.DangerRedText, "Offline")
        else -> Triple(SetupHubColors.Muted, SetupHubColors.TextSecondary, "LAN")
    }
    Surface(
        color = bg,
        shape = RoundedCornerShape(99.dp),
    ) {
        Text(
            text = label,
            color = fg,
            fontSize = 10.5.sp,
            fontWeight = FontWeight.SemiBold,
            modifier = Modifier.padding(horizontal = 8.dp, vertical = 2.dp),
        )
    }
}

@Composable
private fun ModeChip(
    label: String,
    selected: Boolean,
    accent: Color,
    modifier: Modifier = Modifier,
    onClick: () -> Unit,
) {
    Surface(
        color = if (selected) accent.copy(alpha = 0.2f) else SetupHubColors.Muted,
        shape = RoundedCornerShape(10.dp),
        border = BorderStroke(
            width = 1.dp,
            color = if (selected) accent else SetupHubColors.Border,
        ),
        modifier = modifier.clickable(onClick = onClick),
    ) {
        Box(
            modifier = Modifier
                .fillMaxWidth()
                .padding(vertical = 9.dp, horizontal = 4.dp),
            contentAlignment = Alignment.Center,
        ) {
            Text(
                text = label,
                color = if (selected) Color.White else SetupHubColors.TextSecondary,
                fontSize = 12.sp,
                fontWeight = FontWeight.SemiBold,
                maxLines = 1,
                overflow = TextOverflow.Ellipsis,
            )
        }
    }
}

@Composable
private fun SectionLabel(text: String) {
    Text(
        text = text,
        style = MaterialTheme.typography.labelMedium,
        color = SetupHubColors.TextSecondary,
        modifier = Modifier.padding(start = 2.dp, top = 2.dp),
    )
}

@Composable
private fun StatusAlertCard(
    icon: ImageVector,
    title: String,
    message: String,
    accent: Color,
) {
    Surface(
        color = accent.copy(alpha = 0.14f),
        shape = RoundedCornerShape(14.dp),
        border = BorderStroke(1.dp, accent.copy(alpha = 0.45f)),
        modifier = Modifier.fillMaxWidth(),
    ) {
        Row(
            modifier = Modifier.padding(14.dp),
            horizontalArrangement = Arrangement.spacedBy(12.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Icon(imageVector = icon, contentDescription = null, tint = accent, modifier = Modifier.size(22.dp))
            Column(verticalArrangement = Arrangement.spacedBy(2.dp)) {
                Text(title, style = MaterialTheme.typography.titleSmall, color = SetupHubColors.TextPrimary)
                Text(message, style = MaterialTheme.typography.bodySmall, color = SetupHubColors.TextSecondary)
            }
        }
    }
}

@Composable
private fun EmptyCard(text: String) {
    Surface(
        color = SetupHubColors.Card,
        shape = RoundedCornerShape(14.dp),
        border = BorderStroke(1.dp, SetupHubColors.Border),
        modifier = Modifier.fillMaxWidth(),
    ) {
        Text(
            text = text,
            style = MaterialTheme.typography.bodySmall,
            color = SetupHubColors.TextSecondary,
            modifier = Modifier.padding(18.dp),
        )
    }
}

@Composable
private fun EmptyLampsOnboardingCard(onOpenSettings: () -> Unit) {
    Surface(
        color = SetupHubColors.Card,
        shape = RoundedCornerShape(16.dp),
        border = BorderStroke(1.dp, SetupHubColors.BorderStrong),
        modifier = Modifier.fillMaxWidth(),
    ) {
        Column(
            modifier = Modifier.padding(20.dp),
            horizontalAlignment = Alignment.CenterHorizontally,
            verticalArrangement = Arrangement.spacedBy(10.dp),
        ) {
            Icon(
                imageVector = Icons.Rounded.UploadFile,
                contentDescription = null,
                tint = SetupHubColors.AccentBlue,
                modifier = Modifier.size(34.dp),
            )
            Text(
                text = "Nenhuma lâmpada configurada",
                style = MaterialTheme.typography.titleMedium,
                color = SetupHubColors.TextPrimary,
            )
            Text(
                text = "Importe seu devices.json (gerado pelo tinytuya wizard) ou cadastre IP e local_key manualmente em Configurações.",
                style = MaterialTheme.typography.bodySmall,
                color = SetupHubColors.TextSecondary,
            )
            Spacer(modifier = Modifier.height(4.dp))
            Button(
                onClick = onOpenSettings,
                colors = ButtonDefaults.buttonColors(containerColor = SetupHubColors.AccentBlue),
                shape = RoundedCornerShape(10.dp),
            ) {
                Icon(Icons.Rounded.Settings, contentDescription = null, modifier = Modifier.size(17.dp))
                Spacer(modifier = Modifier.width(8.dp))
                Text("Abrir Configurações")
            }
        }
    }
}

private fun sceneIconFor(name: String): ImageVector = when (name.trim().lowercase()) {
    "briefcase", "work" -> Icons.Rounded.Work
    "moon", "night" -> Icons.Rounded.DarkMode
    "movie", "film", "relax" -> Icons.Rounded.Movie
    "gamepad", "game" -> Icons.Rounded.SportsEsports
    "sun", "warm" -> Icons.Rounded.WbSunny
    "warning" -> Icons.Rounded.WarningAmber
    else -> Icons.Rounded.AutoAwesome
}
