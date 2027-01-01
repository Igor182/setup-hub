package com.setuphub.luzes.data

import kotlinx.serialization.Serializable

enum class NativeDynamicScene(
    val key: String,
    val label: String,
    val sceneId: Int,
    val hues: List<Int>,
) {
    SLIDE("slide", "Slide (Arco-íris)", 6, listOf(0, 60, 120, 180, 240, 300)),
    OCEAN("ocean", "Oceano", 5, listOf(180, 200, 220, 245)),
    SUNSET("sunset", "Pôr do Sol", 4, listOf(0, 18, 35, 330)),
    NEON("neon", "Neon", 7, listOf(285, 320, 190, 220));

    companion object {
        fun fromKey(key: String?): NativeDynamicScene {
            val normalized = key?.trim()?.lowercase() ?: return SLIDE
            return entries.firstOrNull { it.key == normalized } ?: SLIDE
        }
    }
}

@Serializable
data class LampConfig(
    val deviceId: String,
    val name: String,
    val localKey: String,
    val ipAddress: String = "",
    val version: String = "3.3",
    val bulbType: String = "B",
    val mac: String = "",
    val category: String = "dj",
) {
    val protocolVersionFloat: Float
        get() = version.toFloatOrNull() ?: 3.3f

    val normalizedBulbType: String
        get() = bulbType.trim().uppercase().takeIf { it in setOf("A", "B", "C") } ?: "B"

    val isValid: Boolean
        get() = deviceId.isNotBlank() && localKey.isNotBlank()
}

data class LampState(
    val power: Boolean = false,
    val mode: String = "white", // "white", "colour", "scene"
    val brightness: Int = 800, // 10..1000
    val colourTemp: Int = 500, // 0..1000 (0 = quente, 1000 = frio)
    val colorHex: String = "#3291ff",
    val saturation: Int = 1000, // 0..1000
    val dynamicScene: String = "slide",
    val slideSpeed: Int = 75, // 10..100
    val online: Boolean? = null, // null = ainda não verificado, true = online, false = offline
    val lastError: String? = null,
    val isBusy: Boolean = false,
)

data class LampUiModel(
    val config: LampConfig,
    val state: LampState = LampState(),
)

@Serializable
data class LampAction(
    val power: Boolean? = null,
    val mode: String? = null, // "white", "colour", "scene", "slide"
    val brightness: Int? = null,
    val colourTemp: Int? = null,
    val color: String? = null,
    val saturation: Int? = null,
    val scene: String? = null,
    val speed: Int? = null,
    val ignored: Boolean = false,
    val perLampOverrides: Map<String, LampAction> = emptyMap(),
)

@Serializable
data class LightingScene(
    val id: String,
    val name: String,
    val description: String = "",
    val icon: String = "sparkles",
    val accentHex: String = "#3291ff",
    val isMasterOff: Boolean = false,
    val action: LampAction = LampAction(),
)

data class DiscoveredTuyaDevice(
    val deviceId: String,
    val ipAddress: String,
    val version: String = "3.3",
    val productKey: String = "",
    val mac: String = "",
)

data class ConnectionTestResult(
    val deviceId: String,
    val success: Boolean,
    val latencyMs: Long = 0L,
    val message: String,
)

@Serializable
data class TuyaCloudCredentials(
    val apiRegion: String = "us",
    val apiKey: String = "",
    val apiSecret: String = "",
    val apiDeviceId: String = "",
) {
    val isConfigured: Boolean
        get() = apiKey.isNotBlank() && apiSecret.isNotBlank()
}
