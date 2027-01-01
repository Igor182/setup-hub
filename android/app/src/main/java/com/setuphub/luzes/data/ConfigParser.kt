package com.setuphub.luzes.data

import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.booleanOrNull
import kotlinx.serialization.json.doubleOrNull
import kotlinx.serialization.json.intOrNull

object ConfigParser {
    private val LAMP_CATEGORIES = setOf("dj", "dd", "dc", "fwd", "xdd", "fsd", "gyd", "tyndj", "ykq")
    private val IGNORED_ACTIONS = setOf("ignore", "skip", "none")

    private val json = Json {
        ignoreUnknownKeys = true
        isLenient = true
    }

    /**
     * Aceita os mesmos formatos do Setup Hub desktop/mobile:
     * 1. Array direto do `tinytuya wizard` (`devices.json`).
     * 2. Objeto `config/devices.json` com `smart_lamps` (lista) ou `smart_lamp` (objeto).
     * 3. Objeto wrapper `{"devices": [...]}`.
     */
    fun parseDevicesJson(raw: String): List<LampConfig> {
        val root = json.parseToJsonElement(raw.trim())
        val entries = mutableListOf<JsonObject>()

        when (root) {
            is JsonArray -> {
                root.forEach { el ->
                    if (el is JsonObject) entries.add(el)
                }
            }
            is JsonObject -> {
                val smartLamps = root["smart_lamps"] as? JsonArray
                val devices = root["devices"] as? JsonArray
                val singleLamp = root["smart_lamp"] as? JsonObject

                smartLamps?.forEach { el -> if (el is JsonObject) entries.add(el) }
                devices?.forEach { el -> if (el is JsonObject) entries.add(el) }
                if (singleLamp != null) entries.add(singleLamp)

                // Caso o usuário importe um objeto único de lâmpada diretamente
                if (entries.isEmpty() && (root.containsKey("device_id") || root.containsKey("id"))) {
                    entries.add(root)
                }
            }
            else -> throw IllegalArgumentException("Formato de devices.json não reconhecido.")
        }

        val byId = linkedMapOf<String, LampConfig>()
        entries.forEachIndexed { idx, obj ->
            val parsed = parseSingleLampEntry(obj, fallbackIndex = idx + 1)
            if (parsed != null) {
                byId[parsed.deviceId] = parsed
            }
        }
        return byId.values.toList()
    }

    private fun parseSingleLampEntry(obj: JsonObject, fallbackIndex: Int): LampConfig? {
        val devId = (obj.stringOrNull("device_id") ?: obj.stringOrNull("id")).orEmpty().trim()
        val localKey = (obj.stringOrNull("local_key") ?: obj.stringOrNull("key")).orEmpty().trim()
        if (devId.isBlank() || localKey.isBlank()) return null
        if (devId == "SEU_DEVICE_ID" || localKey == "SUA_LOCAL_KEY") return null

        val category = obj.stringOrNull("category").orEmpty().trim().lowercase()
        val mapping = obj["mapping"] as? JsonObject
        val hasLightDp = mapping != null && (
            mapping.containsKey("20") ||
                mapping.values.any { v ->
                    (v as? JsonObject)?.stringOrNull("code")?.startsWith("switch_led") == true
                }
            )
        if (category.isNotEmpty() && category !in LAMP_CATEGORIES && !hasLightDp) {
            return null
        }

        val rawIp = (obj.stringOrNull("ip_address") ?: obj.stringOrNull("ip")).orEmpty().trim()
        val ip = if (rawIp.lowercase() in setOf("auto", "none", "null")) "" else rawIp

        val rawVer = obj.stringOrNull("version")
            ?: (obj["version"] as? JsonPrimitive)?.doubleOrNull?.toString()
            ?: "3.3"
        val normalizedVersion = normalizeProtocolVersion(rawVer)

        val explicitBulbType = obj.stringOrNull("bulb_type")?.trim()?.uppercase()
        val bulbType = when {
            explicitBulbType in setOf("A", "B", "C") -> explicitBulbType!!
            mapping != null && (mapping.containsKey("20") || mapping.containsKey("21")) -> "B"
            mapping != null && mapping.containsKey("1") && !mapping.containsKey("20") -> "A"
            else -> "B"
        }

        val name = obj.stringOrNull("name")?.trim().takeUnless { it.isNullOrBlank() }
            ?: "Lâmpada $fallbackIndex"

        return LampConfig(
            deviceId = devId,
            name = name,
            localKey = localKey,
            ipAddress = ip,
            version = normalizedVersion,
            bulbType = bulbType,
            mac = obj.stringOrNull("mac").orEmpty().trim().lowercase(),
            category = category.ifEmpty { "dj" },
        )
    }

    fun normalizeProtocolVersion(raw: String?): String {
        val cleaned = raw?.trim().orEmpty()
        return when {
            cleaned.startsWith("3.5") -> "3.5"
            cleaned.startsWith("3.4") -> "3.4"
            cleaned.startsWith("3.3") -> "3.3"
            else -> {
                val f = cleaned.toFloatOrNull() ?: 3.3f
                when {
                    f >= 3.45f -> "3.5"
                    f >= 3.35f -> "3.4"
                    else -> "3.3"
                }
            }
        }
    }

    /**
     * Lê `scenes_config.json` ou `config/scenes.json`, extraindo EXCLUSIVAMENTE a seção
     * `actions.smart_lamp` e ignorando periféricos de desktop (teclado, OpenRGB, DualSense, MIDI).
     */
    fun parseScenesJson(raw: String): List<LightingScene> {
        val root = json.parseToJsonElement(raw.trim())
        val sceneArray: JsonArray = when (root) {
            is JsonArray -> root
            is JsonObject -> root["scenes"] as? JsonArray
                ?: throw IllegalArgumentException("Campo 'scenes' não encontrado no JSON.")
            else -> throw IllegalArgumentException("Formato de scenes_config.json não reconhecido.")
        }

        val result = mutableListOf<LightingScene>()
        for (el in sceneArray) {
            val obj = el as? JsonObject ?: continue
            val id = obj.stringOrNull("id")?.trim().orEmpty()
            if (id.isBlank()) continue
            val isMasterOff = obj.boolOrNull("is_master_off") ?: false
            val actionsObj = obj["actions"] as? JsonObject
            val smartLampObj = (actionsObj?.get("smart_lamp") ?: obj["smart_lamp"]) as? JsonObject

            val action = if (smartLampObj != null) {
                parseLampAction(smartLampObj)
            } else if (isMasterOff) {
                LampAction(power = false)
            } else {
                LampAction(ignored = true)
            }

            // Ignora cenas que não tenham nenhuma ação de iluminação
            if (action.ignored && !isMasterOff) continue

            result.add(
                LightingScene(
                    id = id,
                    name = obj.stringOrNull("name")?.trim().takeUnless { it.isNullOrBlank() } ?: id,
                    description = obj.stringOrNull("description").orEmpty(),
                    icon = obj.stringOrNull("icon")?.trim().takeUnless { it.isNullOrBlank() } ?: "sparkles",
                    accentHex = obj.stringOrNull("accent")?.trim().takeUnless { it.isNullOrBlank() } ?: "#3291ff",
                    isMasterOff = isMasterOff,
                    action = action,
                ),
            )
        }
        return result
    }

    private fun parseLampAction(obj: JsonObject): LampAction {
        val enabled = obj.boolOrNull("enabled")
        val ignore = obj.boolOrNull("ignore") ?: false
        val actionStr = obj.stringOrNull("action")?.trim()?.lowercase()
        if (enabled == false || ignore || (actionStr != null && actionStr in IGNORED_ACTIONS)) {
            return LampAction(ignored = true)
        }

        val overrides = linkedMapOf<String, LampAction>()
        val lampsMap = obj["lamps"] as? JsonObject
        if (lampsMap != null) {
            for ((devId, subEl) in lampsMap) {
                val subObj = subEl as? JsonObject ?: continue
                val parsed = parseLampAction(subObj)
                if (!parsed.ignored) {
                    overrides[devId] = parsed
                }
            }
        }

        return LampAction(
            power = obj.boolOrNull("power"),
            mode = obj.stringOrNull("mode")?.trim()?.lowercase(),
            brightness = obj.intOrNull("brightness"),
            colourTemp = obj.intOrNull("colour_temp") ?: obj.intOrNull("temperature"),
            color = obj.stringOrNull("color")?.trim(),
            saturation = obj.intOrNull("saturation"),
            scene = obj.stringOrNull("scene")?.trim()?.lowercase(),
            speed = obj.intOrNull("speed"),
            ignored = lampsMap != null && overrides.isEmpty() && obj.boolOrNull("power") == null && obj.stringOrNull("mode") == null,
            perLampOverrides = overrides,
        )
    }

    /**
     * Lê o arquivo `tinytuya.json` gerado pelo `tinytuya wizard` para sincronização na Tuya Cloud.
     */
    fun parseTinyTuyaJson(raw: String): TuyaCloudCredentials {
        val root = json.parseToJsonElement(raw.trim()) as? JsonObject
            ?: throw IllegalArgumentException("Formato de tinytuya.json inválido (esperado objeto JSON).")

        val apiRegion = (root.stringOrNull("apiRegion") ?: root.stringOrNull("api_region") ?: "us")
            .trim()
            .lowercase()
            .ifBlank { "us" }
        val apiKey = (root.stringOrNull("apiKey") ?: root.stringOrNull("api_key")).orEmpty().trim()
        val apiSecret = (root.stringOrNull("apiSecret") ?: root.stringOrNull("api_secret")).orEmpty().trim()
        val apiDeviceId = (
            root.stringOrNull("apiDeviceID")
                ?: root.stringOrNull("apiDeviceId")
                ?: root.stringOrNull("api_device_id")
            ).orEmpty().trim()

        if (apiKey.isBlank() || apiSecret.isBlank()) {
            throw IllegalArgumentException("Credenciais 'apiKey' e 'apiSecret' não encontradas no tinytuya.json.")
        }

        return TuyaCloudCredentials(
            apiRegion = apiRegion,
            apiKey = apiKey,
            apiSecret = apiSecret,
            apiDeviceId = apiDeviceId,
        )
    }

    fun defaultScenes(): List<LightingScene> = listOf(
        LightingScene(
            id = "work_focus",
            name = "Trabalho / Foco",
            description = "Branco frio (80%) ideal para foco e leitura.",
            icon = "briefcase",
            accentHex = "#3291ff",
            action = LampAction(
                power = true,
                mode = "white",
                brightness = 800,
                colourTemp = 900,
            ),
        ),
        LightingScene(
            id = "comfort_night",
            name = "Conforto / Noturno",
            description = "Amarelo quente suave (40%) para descansar a vista.",
            icon = "moon",
            accentHex = "#f59e0b",
            action = LampAction(
                power = true,
                mode = "white",
                brightness = 400,
                colourTemp = 100,
            ),
        ),
        LightingScene(
            id = "movie_relax",
            name = "Modo Filme / Relax",
            description = "Luz âmbar bem baixa (20%) para filmes e séries.",
            icon = "movie",
            accentHex = "#34d399",
            action = LampAction(
                power = true,
                mode = "white",
                brightness = 200,
                colourTemp = 50,
            ),
        ),
        LightingScene(
            id = "gaming_mode",
            name = "Modo Jogo",
            description = "Iluminação azul ambiente (30%) para jogar sem reflexo.",
            icon = "gamepad",
            accentHex = "#3291ff",
            action = LampAction(
                power = true,
                mode = "colour",
                color = "#1a3bff",
                brightness = 300,
            ),
        ),
        LightingScene(
            id = "slide_rgb",
            name = "Modo Slide / RGB",
            description = "Transição contínua de cores nativa na lâmpada.",
            icon = "sparkles",
            accentHex = "#a855f7",
            action = LampAction(
                power = true,
                mode = "scene",
                scene = "slide",
                speed = 75,
                brightness = 950,
            ),
        ),
    )

    private fun JsonObject.stringOrNull(key: String): String? {
        val prim = this[key] as? JsonPrimitive ?: return null
        return if (prim.isString) prim.content else prim.content.takeIf { it != "null" }
    }

    private fun JsonObject.boolOrNull(key: String): Boolean? =
        (this[key] as? JsonPrimitive)?.booleanOrNull

    private fun JsonObject.intOrNull(key: String): Int? =
        (this[key] as? JsonPrimitive)?.intOrNull
            ?: (this[key] as? JsonPrimitive)?.doubleOrNull?.toInt()
}
