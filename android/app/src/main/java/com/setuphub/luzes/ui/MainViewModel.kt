package com.setuphub.luzes.ui

import android.app.Application
import android.content.Context
import android.net.ConnectivityManager
import android.net.NetworkCapabilities
import android.net.Uri
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.viewModelScope
import com.setuphub.luzes.data.ConfigParser
import com.setuphub.luzes.data.ConnectionTestResult
import com.setuphub.luzes.data.DiscoveredTuyaDevice
import com.setuphub.luzes.data.LampAction
import com.setuphub.luzes.data.LampConfig
import com.setuphub.luzes.data.LampState
import com.setuphub.luzes.data.LampUiModel
import com.setuphub.luzes.data.LightingScene
import com.setuphub.luzes.data.LocalStorage
import com.setuphub.luzes.data.TuyaCloudCredentials
import com.setuphub.luzes.tuya.TuyaCloudClient
import com.setuphub.luzes.tuya.TuyaLanClient
import com.setuphub.luzes.tuya.TuyaProtocol
import com.setuphub.luzes.tuya.TuyaUdpDiscovery
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.async
import kotlinx.coroutines.awaitAll
import kotlinx.coroutines.coroutineScope
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

data class MainUiState(
    val lamps: List<LampUiModel> = emptyList(),
    val scenes: List<LightingScene> = emptyList(),
    val activeSceneId: String? = null,
    val isRefreshing: Boolean = false,
    val isMasterOffBusy: Boolean = false,
    val isScanningUdp: Boolean = false,
    val isSyncingCloud: Boolean = false,
    val cloudCredentials: TuyaCloudCredentials = TuyaCloudCredentials(),
    val isWifiConnected: Boolean = true,
    val discoveredDevices: List<DiscoveredTuyaDevice> = emptyList(),
    val pendingIpUpdates: Map<String, DiscoveredTuyaDevice> = emptyMap(),
    val testingDeviceIds: Set<String> = emptySet(),
    val connectionTests: Map<String, ConnectionTestResult> = emptyMap(),
    val bannerMessage: String? = null,
    val bannerIsError: Boolean = false,
)

class MainViewModel(application: Application) : AndroidViewModel(application) {
    private val storage = LocalStorage(application)
    private val lanClient = TuyaLanClient()
    private val cloudClient = TuyaCloudClient()
    private val udpDiscovery = TuyaUdpDiscovery(application)

    private val _uiState = MutableStateFlow(MainUiState())
    val uiState: StateFlow<MainUiState> = _uiState.asStateFlow()

    private val debounceJobs = mutableMapOf<String, Job>()

    init {
        val savedLamps = storage.loadLamps()
        val savedScenes = storage.loadScenes()
        val savedCloud = storage.loadCloudCredentials()
        _uiState.value = MainUiState(
            lamps = savedLamps.map { LampUiModel(config = it) },
            scenes = savedScenes,
            cloudCredentials = savedCloud,
            isWifiConnected = checkWifiConnected(),
        )
        if (savedLamps.isNotEmpty()) {
            refreshAllLamps()
        }
    }

    fun clearBanner() {
        _uiState.update { it.copy(bannerMessage = null, bannerIsError = false) }
    }

    private fun showBanner(message: String, isError: Boolean = false) {
        _uiState.update { it.copy(bannerMessage = message, bannerIsError = isError) }
    }

    fun checkWifiConnected(): Boolean {
        val cm = getApplication<Application>().getSystemService(Context.CONNECTIVITY_SERVICE) as? ConnectivityManager
            ?: return true
        val active = cm.activeNetwork ?: return false
        val caps = cm.getNetworkCapabilities(active) ?: return false
        return caps.hasTransport(NetworkCapabilities.TRANSPORT_WIFI) ||
            caps.hasTransport(NetworkCapabilities.TRANSPORT_ETHERNET)
    }

    fun refreshAllLamps() {
        val wifiOk = checkWifiConnected()
        _uiState.update { it.copy(isWifiConnected = wifiOk) }

        val currentLamps = _uiState.value.lamps
        if (currentLamps.isEmpty()) return

        viewModelScope.launch {
            _uiState.update { it.copy(isRefreshing = true) }
            coroutineScope {
                currentLamps.map { lamp ->
                    async {
                        val res = lanClient.queryStatus(lamp.config)
                        lamp.config.deviceId to res
                    }
                }.awaitAll()
            }.forEach { (devId, res) ->
                updateLampState(devId) { cfg, state ->
                    res.fold(
                        onSuccess = { q ->
                            TuyaProtocol.applyDpsToState(state, q.dps, cfg.normalizedBulbType).copy(
                                online = true,
                                lastError = null,
                                isBusy = false,
                            )
                        },
                        onFailure = { err ->
                            state.copy(
                                online = false,
                                lastError = err.message ?: "Lâmpada offline",
                                isBusy = false,
                            )
                        },
                    )
                }
            }
            _uiState.update { it.copy(isRefreshing = false) }
        }
    }

    fun turnOffAll() {
        val wifiOk = checkWifiConnected()
        _uiState.update { it.copy(isWifiConnected = wifiOk) }
        val lamps = _uiState.value.lamps
        if (lamps.isEmpty()) {
            showBanner("Importe ou adicione ao menos uma lâmpada em Configurações.", isError = true)
            return
        }

        viewModelScope.launch {
            _uiState.update { it.copy(isMasterOffBusy = true, activeSceneId = "all_off") }
            val results = coroutineScope {
                lamps.map { lamp ->
                    async { executeActionInternal(lamp.config.deviceId, LampAction(power = false)) }
                }.awaitAll()
            }
            val okCount = results.count { it.isSuccess }
            val failCount = results.size - okCount
            _uiState.update { it.copy(isMasterOffBusy = false) }

            when {
                failCount == 0 -> showBanner("Todas as lâmpadas apagadas ($okCount/${results.size}).")
                okCount > 0 -> showBanner("$okCount apagada(s), $failCount offline/sem resposta.", isError = true)
                else -> showBanner("Nenhuma lâmpada respondeu — verifique o Wi-Fi.", isError = true)
            }
        }
    }

    fun applyScene(scene: LightingScene) {
        val wifiOk = checkWifiConnected()
        _uiState.update { it.copy(isWifiConnected = wifiOk) }
        if (scene.isMasterOff) {
            turnOffAll()
            return
        }

        val lamps = _uiState.value.lamps
        if (lamps.isEmpty()) {
            showBanner("Nenhuma lâmpada configurada.", isError = true)
            return
        }

        val action = scene.action
        if (action.ignored) {
            showBanner("Cena '${scene.name}' não possui ação de iluminação.")
            return
        }

        viewModelScope.launch {
            _uiState.update { it.copy(activeSceneId = scene.id) }
            val targets: List<Pair<String, LampAction>> = if (action.perLampOverrides.isNotEmpty()) {
                lamps.mapNotNull { lamp ->
                    val override = action.perLampOverrides[lamp.config.deviceId]
                    if (override != null && !override.ignored) lamp.config.deviceId to override else null
                }
            } else {
                lamps.map { it.config.deviceId to action }
            }

            if (targets.isEmpty()) {
                showBanner("Nenhuma lâmpada configurada corresponde a esta cena.", isError = true)
                return@launch
            }

            val results = coroutineScope {
                targets.map { (devId, lampAction) ->
                    async { executeActionInternal(devId, lampAction) }
                }.awaitAll()
            }
            val okCount = results.count { it.isSuccess }
            val failCount = results.size - okCount
            if (failCount == 0) {
                showBanner("Cena aplicada: ${scene.name}")
            } else {
                showBanner("Cena '${scene.name}': $okCount OK, $failCount offline.", isError = true)
            }
        }
    }

    fun toggleLampPower(deviceId: String, turnOn: Boolean) {
        sendLampAction(deviceId, LampAction(power = turnOn), debounceMs = 0L)
    }

    fun setLampWhite(deviceId: String, brightness: Int, colourTemp: Int, debounceMs: Long = 0L) {
        sendLampAction(
            deviceId = deviceId,
            action = LampAction(
                power = true,
                mode = "white",
                brightness = brightness.coerceIn(10, 1000),
                colourTemp = colourTemp.coerceIn(0, 1000),
            ),
            debounceMs = debounceMs,
        )
    }

    fun setLampColor(deviceId: String, colorHex: String, brightness: Int? = null, debounceMs: Long = 0L) {
        sendLampAction(
            deviceId = deviceId,
            action = LampAction(
                power = true,
                mode = "colour",
                color = colorHex,
                brightness = brightness?.coerceIn(10, 1000),
            ),
            debounceMs = debounceMs,
        )
    }

    fun setLampDynamicScene(
        deviceId: String,
        sceneKey: String,
        speed: Int,
        brightness: Int,
        debounceMs: Long = 0L,
    ) {
        sendLampAction(
            deviceId = deviceId,
            action = LampAction(
                power = true,
                mode = "scene",
                scene = sceneKey,
                speed = speed.coerceIn(10, 100),
                brightness = brightness.coerceIn(10, 1000),
            ),
            debounceMs = debounceMs,
        )
    }

    fun setLampBrightness(deviceId: String, brightness: Int, debounceMs: Long = 150L) {
        sendLampAction(
            deviceId = deviceId,
            action = LampAction(brightness = brightness.coerceIn(10, 1000)),
            debounceMs = debounceMs,
        )
    }

    private fun sendLampAction(deviceId: String, action: LampAction, debounceMs: Long) {
        // Atualização otimista imediata na UI para sliders responsivos
        val lamp = _uiState.value.lamps.firstOrNull { it.config.deviceId == deviceId } ?: return
        val (_, optimistic) = TuyaProtocol.buildDpsForAction(action, lamp.config.normalizedBulbType, lamp.state)
        updateLampState(deviceId) { _, _ -> optimistic }
        _uiState.update { it.copy(activeSceneId = null, isWifiConnected = checkWifiConnected()) }

        debounceJobs[deviceId]?.cancel()
        debounceJobs[deviceId] = viewModelScope.launch {
            if (debounceMs > 0L) {
                delay(debounceMs)
            }
            val result = executeActionInternal(deviceId, action)
            result.onFailure { err ->
                showBanner("${lamp.config.name}: ${err.message}", isError = true)
            }
        }
    }

    private suspend fun executeActionInternal(deviceId: String, action: LampAction): Result<Unit> {
        val current = _uiState.value.lamps.firstOrNull { it.config.deviceId == deviceId }
            ?: return Result.failure(IllegalArgumentException("Lâmpada não encontrada"))

        val (dps, optimisticState) = TuyaProtocol.buildDpsForAction(
            action = action,
            bulbType = current.config.normalizedBulbType,
            currentState = current.state,
        )

        updateLampState(deviceId) { _, _ -> optimisticState.copy(isBusy = true) }

        val res = lanClient.sendDps(current.config, dps)
        return res.fold(
            onSuccess = { returnedDps ->
                updateLampState(deviceId) { cfg, _ ->
                    val merged = if (returnedDps.isNotEmpty()) {
                        TuyaProtocol.applyDpsToState(optimisticState, returnedDps, cfg.normalizedBulbType)
                    } else {
                        optimisticState
                    }
                    merged.copy(online = true, lastError = null, isBusy = false)
                }
                Result.success(Unit)
            },
            onFailure = { err ->
                updateLampState(deviceId) { _, _ ->
                    current.state.copy(
                        online = false,
                        lastError = err.message ?: "Falha na comunicação LAN",
                        isBusy = false,
                    )
                }
                Result.failure(err)
            },
        )
    }

    fun scanUdpAndRefreshIps() {
        val wifiOk = checkWifiConnected()
        _uiState.update { it.copy(isWifiConnected = wifiOk) }
        if (!wifiOk) {
            showBanner("Conecte-se ao Wi-Fi local para descobrir lâmpadas Tuya.", isError = true)
            return
        }

        viewModelScope.launch {
            _uiState.update { it.copy(isScanningUdp = true) }
            val found = udpDiscovery.scan(durationMs = 3800L)

            val byId = found.associateBy { it.deviceId }
            val byMac = found.filter { it.mac.isNotBlank() }.associateBy { it.mac.lowercase() }

            val pendingUpdates = linkedMapOf<String, DiscoveredTuyaDevice>()
            _uiState.value.lamps.forEach { item ->
                val cfg = item.config
                val match = byId[cfg.deviceId] ?: cfg.mac.takeIf { it.isNotBlank() }?.let { byMac[it.lowercase()] }
                if (match != null && (match.ipAddress != cfg.ipAddress || match.version != cfg.version)) {
                    pendingUpdates[cfg.deviceId] = match
                }
            }

            _uiState.update {
                it.copy(
                    discoveredDevices = found,
                    pendingIpUpdates = pendingUpdates,
                    isScanningUdp = false,
                )
            }

            val msg = when {
                pendingUpdates.isNotEmpty() ->
                    "${pendingUpdates.size} novo(s) IP(s) detectado(s) via UDP — toque em 'Aplicar novo IP' para salvar."
                found.isNotEmpty() ->
                    "${found.size} dispositivo(s) encontrado(s) na rede local (IPs já atualizados)."
                else ->
                    "Nenhum broadcast Tuya recebido (6666/6667). Verifique se está no mesmo Wi-Fi."
            }
            showBanner(msg, isError = found.isEmpty())
        }
    }

    fun applyDiscoveredIp(deviceId: String) {
        val match = _uiState.value.pendingIpUpdates[deviceId] ?: return
        val updatedLamps = _uiState.value.lamps.map { item ->
            if (item.config.deviceId == deviceId) {
                item.copy(
                    config = item.config.copy(
                        ipAddress = match.ipAddress,
                        version = match.version.ifBlank { item.config.version },
                        mac = match.mac.ifBlank { item.config.mac },
                    ),
                    state = item.state.copy(lastError = null),
                )
            } else {
                item
            }
        }
        storage.saveLamps(updatedLamps.map { it.config })
        _uiState.update {
            it.copy(
                lamps = updatedLamps,
                pendingIpUpdates = it.pendingIpUpdates - deviceId,
            )
        }
        val lampName = updatedLamps.firstOrNull { it.config.deviceId == deviceId }?.config?.name ?: deviceId
        showBanner("IP de '$lampName' atualizado para ${match.ipAddress}.")
        refreshAllLamps()
    }

    fun applyAllDiscoveredIps() {
        val pending = _uiState.value.pendingIpUpdates
        if (pending.isEmpty()) return
        val updatedLamps = _uiState.value.lamps.map { item ->
            val match = pending[item.config.deviceId]
            if (match != null) {
                item.copy(
                    config = item.config.copy(
                        ipAddress = match.ipAddress,
                        version = match.version.ifBlank { item.config.version },
                        mac = match.mac.ifBlank { item.config.mac },
                    ),
                    state = item.state.copy(lastError = null),
                )
            } else {
                item
            }
        }
        storage.saveLamps(updatedLamps.map { it.config })
        _uiState.update {
            it.copy(
                lamps = updatedLamps,
                pendingIpUpdates = emptyMap(),
            )
        }
        showBanner("${pending.size} IP(s) aplicado(s) e salvo(s)!")
        refreshAllLamps()
    }

    fun testDraftConnection(draft: LampConfig, onResult: (ConnectionTestResult) -> Unit) {
        viewModelScope.launch {
            val res = lanClient.testConnection(
                draft.copy(
                    deviceId = draft.deviceId.trim(),
                    localKey = draft.localKey.trim(),
                    ipAddress = draft.ipAddress.trim(),
                    version = ConfigParser.normalizeProtocolVersion(draft.version),
                    bulbType = draft.normalizedBulbType,
                ),
            )
            onResult(res)
        }
    }

    fun findDeviceIpViaUdp(deviceId: String, onFound: (DiscoveredTuyaDevice?) -> Unit) {
        viewModelScope.launch {
            val found = udpDiscovery.scan(durationMs = 3500L)
            _uiState.update { it.copy(discoveredDevices = found) }
            val cleanId = deviceId.trim()
            val match = if (cleanId.isNotBlank()) {
                found.firstOrNull { it.deviceId.equals(cleanId, ignoreCase = true) }
            } else {
                found.firstOrNull()
            }
            onFound(match)
        }
    }

    fun testLampConnection(lamp: LampConfig) {
        val wifiOk = checkWifiConnected()
        _uiState.update { it.copy(isWifiConnected = wifiOk) }

        viewModelScope.launch {
            _uiState.update { it.copy(testingDeviceIds = it.testingDeviceIds + lamp.deviceId) }
            val result = lanClient.testConnection(lamp)
            _uiState.update { state ->
                state.copy(
                    testingDeviceIds = state.testingDeviceIds - lamp.deviceId,
                    connectionTests = state.connectionTests + (lamp.deviceId to result),
                )
            }
            updateLampState(lamp.deviceId) { _, st ->
                st.copy(
                    online = result.success,
                    lastError = if (result.success) null else result.message,
                )
            }
            showBanner("${lamp.name}: ${result.message}", isError = !result.success)
        }
    }

    fun importTinyTuyaFromUri(uri: Uri) {
        viewModelScope.launch {
            val outcome = withContext(Dispatchers.IO) {
                runCatching {
                    val content = getApplication<Application>().contentResolver
                        .openInputStream(uri)?.bufferedReader(Charsets.UTF_8)?.use { it.readText() }
                        ?: throw IllegalStateException("Não foi possível ler o arquivo selecionado.")
                    ConfigParser.parseTinyTuyaJson(content)
                }
            }

            outcome.fold(
                onSuccess = { creds ->
                    storage.saveCloudCredentials(creds)
                    _uiState.update { it.copy(cloudCredentials = creds) }
                    showBanner("tinytuya.json salvo! Sincronizando chaves com a Tuya Cloud…")
                    syncCloudKeysAndIps()
                },
                onFailure = { err ->
                    showBanner("Erro ao importar tinytuya.json: ${err.message}", isError = true)
                },
            )
        }
    }

    fun saveCloudCredentials(credentials: TuyaCloudCredentials) {
        val clean = TuyaCloudCredentials(
            apiRegion = credentials.apiRegion.trim().lowercase().ifBlank { "us" },
            apiKey = credentials.apiKey.trim(),
            apiSecret = credentials.apiSecret.trim(),
            apiDeviceId = credentials.apiDeviceId.trim(),
        )
        if (!clean.isConfigured) {
            showBanner("Informe ao menos API Key e API Secret da Tuya Cloud.", isError = true)
            return
        }
        storage.saveCloudCredentials(clean)
        _uiState.update { it.copy(cloudCredentials = clean) }
        showBanner("Credenciais Tuya Cloud salvas no dispositivo.")
    }

    fun syncCloudKeysAndIps() {
        if (_uiState.value.isSyncingCloud) return
        val creds = _uiState.value.cloudCredentials
        if (!creds.isConfigured) {
            showBanner(
                "Importe o arquivo tinytuya.json em Configurações para sincronizar chaves pela nuvem.",
                isError = true,
            )
            return
        }

        val wifiOk = checkWifiConnected()
        _uiState.update { it.copy(isWifiConnected = wifiOk, isSyncingCloud = true) }

        viewModelScope.launch {
            val currentLamps = _uiState.value.lamps
            val knownIds = currentLamps.map { it.config.deviceId }.toSet()

            val (cloudResult, discovered) = coroutineScope {
                val cloudDeferred = async {
                    cloudClient.fetchLamps(
                        credentials = creds,
                        fallbackDeviceIds = currentLamps.map { it.config.deviceId },
                        knownLampIds = knownIds,
                    )
                }
                val udpDeferred = async {
                    runCatching { udpDiscovery.scan(durationMs = 3500L) }.getOrDefault(emptyList())
                }
                cloudDeferred.await() to udpDeferred.await()
            }

            cloudResult.fold(
                onSuccess = { cloudLamps ->
                    val lanById = discovered.associateBy { it.deviceId }
                    val lanByMac = discovered
                        .filter { it.mac.isNotBlank() }
                        .associateBy { it.mac.lowercase() }

                    val merged = linkedMapOf<String, LampUiModel>()
                    currentLamps.forEach { merged[it.config.deviceId] = it }

                    var keysUpdated = 0
                    var ipsUpdated = 0

                    for (cloudCfg in cloudLamps) {
                        val existing = merged[cloudCfg.deviceId]
                        val lanMatch = lanById[cloudCfg.deviceId]
                            ?: cloudCfg.mac.takeIf { it.isNotBlank() }?.let { lanByMac[it.lowercase()] }
                        val newIp = lanMatch?.ipAddress?.trim().orEmpty()
                        val newVer = lanMatch?.version?.trim().orEmpty()

                        if (existing != null) {
                            val oldCfg = existing.config
                            val keyChanged = oldCfg.localKey != cloudCfg.localKey
                            val ipChanged = newIp.isNotBlank() && oldCfg.ipAddress != newIp
                            if (keyChanged) keysUpdated++
                            if (ipChanged) ipsUpdated++

                            val updatedCfg = oldCfg.copy(
                                name = oldCfg.name.ifBlank { cloudCfg.name },
                                localKey = cloudCfg.localKey,
                                ipAddress = newIp.ifBlank { oldCfg.ipAddress },
                                version = newVer.ifBlank { oldCfg.version },
                                mac = cloudCfg.mac.ifBlank { oldCfg.mac },
                                category = cloudCfg.category.ifBlank { oldCfg.category },
                            )
                            merged[cloudCfg.deviceId] = existing.copy(
                                config = updatedCfg,
                                state = existing.state.copy(lastError = null),
                            )
                        } else {
                            keysUpdated++
                            if (newIp.isNotBlank()) ipsUpdated++
                            val newCfg = cloudCfg.copy(
                                ipAddress = newIp,
                                version = newVer.ifBlank { cloudCfg.version },
                            )
                            merged[cloudCfg.deviceId] = LampUiModel(config = newCfg)
                        }
                    }

                    val finalList = merged.values.toList()
                    storage.saveLamps(finalList.map { it.config })
                    _uiState.update {
                        it.copy(
                            lamps = finalList,
                            discoveredDevices = discovered,
                            pendingIpUpdates = emptyMap(),
                            isSyncingCloud = false,
                        )
                    }

                    val msg = if (keysUpdated > 0 || ipsUpdated > 0) {
                        "Sincronizado! $keysUpdated chave(s) e $ipsUpdated IP(s) atualizados."
                    } else {
                        "Chaves e IPs já estão atualizados (${cloudLamps.size} lâmpada(s))."
                    }
                    showBanner(msg)
                    refreshAllLamps()
                },
                onFailure = { err ->
                    _uiState.update { it.copy(isSyncingCloud = false) }
                    showBanner("Falha ao sincronizar com Tuya Cloud: ${err.message}", isError = true)
                },
            )
        }
    }

    fun importDevicesFromUri(uri: Uri) {
        viewModelScope.launch {
            val outcome = withContext(Dispatchers.IO) {
                runCatching {
                    val content = getApplication<Application>().contentResolver
                        .openInputStream(uri)?.bufferedReader(Charsets.UTF_8)?.use { it.readText() }
                        ?: throw IllegalStateException("Não foi possível ler o arquivo selecionado.")
                    ConfigParser.parseDevicesJson(content)
                }
            }

            outcome.fold(
                onSuccess = { imported ->
                    if (imported.isEmpty()) {
                        showBanner("Nenhuma lâmpada válida encontrada no devices.json.", isError = true)
                        return@fold
                    }
                    // Mescla preservando lâmpadas já cadastradas e atualizando as com mesmo deviceId
                    val merged = linkedMapOf<String, LampUiModel>()
                    _uiState.value.lamps.forEach { merged[it.config.deviceId] = it }
                    imported.forEach { cfg ->
                        val existingState = merged[cfg.deviceId]?.state ?: LampState()
                        merged[cfg.deviceId] = LampUiModel(config = cfg, state = existingState.copy(lastError = null))
                    }
                    val finalList = merged.values.toList()
                    storage.saveLamps(finalList.map { it.config })
                    _uiState.update { it.copy(lamps = finalList) }
                    showBanner("${imported.size} lâmpada(s) importada(s) com sucesso!")
                    refreshAllLamps()
                },
                onFailure = { err ->
                    showBanner("Erro ao importar devices.json: ${err.message}", isError = true)
                },
            )
        }
    }

    fun importScenesFromUri(uri: Uri) {
        viewModelScope.launch {
            val outcome = withContext(Dispatchers.IO) {
                runCatching {
                    val content = getApplication<Application>().contentResolver
                        .openInputStream(uri)?.bufferedReader(Charsets.UTF_8)?.use { it.readText() }
                        ?: throw IllegalStateException("Não foi possível ler o arquivo selecionado.")
                    ConfigParser.parseScenesJson(content)
                }
            }

            outcome.fold(
                onSuccess = { imported ->
                    val nonMaster = imported.filterNot { it.isMasterOff }
                    if (nonMaster.isEmpty()) {
                        showBanner("Nenhuma cena de iluminação encontrada no arquivo.", isError = true)
                        return@fold
                    }
                    storage.saveScenes(nonMaster)
                    _uiState.update { it.copy(scenes = nonMaster, activeSceneId = null) }
                    showBanner("${nonMaster.size} cena(s) de iluminação importada(s)!")
                },
                onFailure = { err ->
                    showBanner("Erro ao importar scenes_config.json: ${err.message}", isError = true)
                },
            )
        }
    }

    fun resetScenesToDefault() {
        val defaults = storage.resetScenesToDefault()
        _uiState.update { it.copy(scenes = defaults, activeSceneId = null) }
        showBanner("Cenas padrão restauradas.")
    }

    fun upsertScene(scene: LightingScene, originalId: String? = null) {
        val cleanName = scene.name.trim()
        if (cleanName.isBlank()) {
            showBanner("Informe um nome para a cena.", isError = true)
            return
        }
        val list = _uiState.value.scenes.toMutableList()
        val matchId = originalId?.takeIf { it.isNotBlank() } ?: scene.id.takeIf { it.isNotBlank() }
        val existingIdx = if (matchId != null) list.indexOfFirst { it.id == matchId } else -1

        val finalId = if (existingIdx >= 0) {
            list[existingIdx].id
        } else {
            generateUniqueSceneId(cleanName, list.map { it.id }.toSet())
        }

        val cleanScene = scene.copy(
            id = finalId,
            name = cleanName,
            description = scene.description.trim(),
            icon = scene.icon.trim().ifBlank { "sparkles" },
            accentHex = scene.accentHex.trim().ifBlank { "#3291ff" },
            isMasterOff = false,
        )

        if (existingIdx >= 0) {
            list[existingIdx] = cleanScene
        } else {
            list.add(cleanScene)
        }
        storage.saveScenes(list)
        _uiState.update { it.copy(scenes = list) }
        showBanner(
            if (existingIdx >= 0) "Cena '${cleanScene.name}' atualizada!"
            else "Cena '${cleanScene.name}' criada!",
        )
    }

    fun deleteScene(sceneId: String) {
        val list = _uiState.value.scenes.filterNot { it.id == sceneId }
        storage.saveScenes(list)
        _uiState.update {
            it.copy(
                scenes = list,
                activeSceneId = if (it.activeSceneId == sceneId) null else it.activeSceneId,
            )
        }
        showBanner("Cena removida.")
    }

    private fun generateUniqueSceneId(name: String, existingIds: Set<String>): String {
        val normalized = java.text.Normalizer.normalize(name, java.text.Normalizer.Form.NFD)
            .replace(Regex("[\\p{InCombiningDiacriticalMarks}]"), "")
            .lowercase()
            .replace(Regex("[^a-z0-9]+"), "_")
            .trim('_')
            .ifBlank { "cena" }
        if (normalized !in existingIds) return normalized
        var idx = 2
        while ("${normalized}_$idx" in existingIds) idx++
        return "${normalized}_$idx"
    }

    fun upsertLamp(config: LampConfig, previousDeviceId: String? = null) {
        val clean = config.copy(
            deviceId = config.deviceId.trim(),
            name = config.name.trim().ifBlank { "Lâmpada Smart" },
            localKey = config.localKey.trim(),
            ipAddress = config.ipAddress.trim(),
            version = ConfigParser.normalizeProtocolVersion(config.version),
            bulbType = config.normalizedBulbType,
        )
        if (!clean.isValid) {
            showBanner("Device ID e Local Key são obrigatórios.", isError = true)
            return
        }

        val list = _uiState.value.lamps.toMutableList()
        val matchId = previousDeviceId ?: clean.deviceId
        val idx = list.indexOfFirst { it.config.deviceId == matchId }
        if (idx >= 0) {
            val prevState = list[idx].state.copy(lastError = null)
            list[idx] = LampUiModel(config = clean, state = prevState)
        } else {
            list.add(LampUiModel(config = clean))
        }

        storage.saveLamps(list.map { it.config })
        _uiState.update { it.copy(lamps = list) }
        showBanner("Lâmpada '${clean.name}' salva.")
    }

    fun deleteLamp(deviceId: String) {
        val list = _uiState.value.lamps.filterNot { it.config.deviceId == deviceId }
        storage.saveLamps(list.map { it.config })
        _uiState.update {
            it.copy(
                lamps = list,
                connectionTests = it.connectionTests - deviceId,
            )
        }
        showBanner("Lâmpada removida.")
    }

    private fun updateLampState(deviceId: String, transform: (LampConfig, LampState) -> LampState) {
        _uiState.update { current ->
            current.copy(
                lamps = current.lamps.map { item ->
                    if (item.config.deviceId == deviceId) {
                        item.copy(state = transform(item.config, item.state))
                    } else {
                        item
                    }
                },
            )
        }
    }
}
