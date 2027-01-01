package com.setuphub.luzes.tuya

import com.setuphub.luzes.data.LampConfig
import com.setuphub.luzes.data.TuyaCloudCredentials
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.booleanOrNull
import java.net.HttpURLConnection
import java.net.URL

/**
 * Cliente HTTPS nativo para Tuya Cloud OpenAPI (algoritmo de assinatura HMAC-SHA256 v2,
 * compatível com `tinytuya.Cloud.getdevices()`).
 *
 * Usado sob demanda para sincronizar novas `local_key` quando uma lâmpada é resetada/repareada
 * no app da Tuya, sem depender de PC ou Termux.
 */
class TuyaCloudClient(
    private val connectTimeoutMs: Int = 10_000,
    private val readTimeoutMs: Int = 10_000,
) {
    private val json = Json {
        ignoreUnknownKeys = true
        isLenient = true
    }

    suspend fun fetchLamps(
        credentials: TuyaCloudCredentials,
        fallbackDeviceIds: List<String> = emptyList(),
        knownLampIds: Set<String> = emptySet(),
    ): Result<List<LampConfig>> = withContext(Dispatchers.IO) {
        runCatching {
            require(credentials.isConfigured) {
                "Credenciais Tuya Cloud não configuradas. Importe o tinytuya.json em Configurações."
            }

            val host = hostForRegion(credentials.apiRegion)
            val token = requestAccessToken(host, credentials)

            val candidateIds = credentials.apiDeviceId
                .split(",")
                .map { it.trim() }
                .filter { it.isNotBlank() }
                .ifEmpty { fallbackDeviceIds.map { it.trim() }.filter { it.isNotBlank() } }

            val rawDevices = mutableListOf<JsonObject>()

            if (candidateIds.isNotEmpty()) {
                val uids = linkedSetOf<String>()
                var lastUidError: String? = null
                for (devId in candidateIds) {
                    val info = cloudGet(host, "/v1.0/devices/$devId", credentials, token)
                    if (info.isSuccess()) {
                        val uid = (info["result"] as? JsonObject)?.stringOrNull("uid").orEmpty().trim()
                        if (uid.isNotBlank()) {
                            uids.add(uid)
                        }
                    } else {
                        lastUidError = info.errorMessage()
                    }
                }

                if (uids.isNotEmpty()) {
                    for (uid in uids) {
                        val devResp = cloudGet(host, "/v1.0/users/$uid/devices", credentials, token)
                        if (!devResp.isSuccess()) {
                            throw IllegalStateException("Erro na Tuya Cloud ao listar dispositivos: ${devResp.errorMessage()}")
                        }
                        val arr = devResp["result"] as? JsonArray
                        arr?.forEach { el ->
                            if (el is JsonObject) rawDevices.add(el)
                        }
                    }
                } else {
                    // Fallback para endpoint v1.0/iot-01 caso o apiDeviceID antigo não exista mais
                    rawDevices.addAll(fetchViaAssociatedUsers(host, credentials, token, lastUidError))
                }
            } else {
                rawDevices.addAll(fetchViaAssociatedUsers(host, credentials, token, null))
            }

            parseCloudDeviceList(rawDevices, knownLampIds)
        }
    }

    private fun fetchViaAssociatedUsers(
        host: String,
        credentials: TuyaCloudCredentials,
        token: String,
        previousError: String?,
    ): List<JsonObject> {
        val resp = cloudGet(
            host = host,
            pathWithQuery = "/v1.0/iot-01/associated-users/devices?size=50",
            credentials = credentials,
            accessToken = token,
        )
        if (!resp.isSuccess()) {
            val detail = resp.errorMessage()
            val extra = if (!previousError.isNullOrBlank()) " ($previousError)" else ""
            throw IllegalStateException("Erro na Tuya Cloud: $detail$extra")
        }

        val resultObj = resp["result"] as? JsonObject ?: return emptyList()
        val initial = (resultObj["devices"] as? JsonArray)
            ?.mapNotNull { it as? JsonObject }
            .orEmpty()

        val merged = linkedMapOf<String, JsonObject>()
        val uids = linkedSetOf<String>()
        for (dev in initial) {
            val id = dev.stringOrNull("id").orEmpty().trim()
            if (id.isNotBlank()) merged[id] = dev
            val uid = dev.stringOrNull("uid").orEmpty().trim()
            if (uid.isNotBlank()) uids.add(uid)
        }

        // Consulta adicional por UID em /v1.3/iot-03/devices para garantir local_key (igual ao tinytuya)
        for (uid in uids) {
            val byUid = cloudGet(
                host = host,
                pathWithQuery = "/v1.3/iot-03/devices?page_size=75&source_id=$uid&source_type=tuyaUser",
                credentials = credentials,
                accessToken = token,
            )
            if (byUid.isSuccess()) {
                val list = ((byUid["result"] as? JsonObject)?.get("list") as? JsonArray)
                    ?.mapNotNull { it as? JsonObject }
                    .orEmpty()
                for (dev in list) {
                    val id = dev.stringOrNull("id").orEmpty().trim()
                    if (id.isNotBlank()) {
                        merged[id] = dev
                    }
                }
            }
        }

        return merged.values.toList()
    }

    private fun requestAccessToken(host: String, credentials: TuyaCloudCredentials): String {
        val resp = cloudGet(
            host = host,
            pathWithQuery = "/v1.0/token?grant_type=1",
            credentials = credentials,
            accessToken = null,
        )
        if (!resp.isSuccess()) {
            throw IllegalStateException("Falha ao autenticar na Tuya Cloud: ${resp.errorMessage()}")
        }
        val token = (resp["result"] as? JsonObject)?.stringOrNull("access_token").orEmpty().trim()
        if (token.isBlank()) {
            throw IllegalStateException("Tuya Cloud não retornou access_token.")
        }
        return token
    }

    private fun cloudGet(
        host: String,
        pathWithQuery: String,
        credentials: TuyaCloudCredentials,
        accessToken: String?,
    ): JsonObject {
        val nowMs = System.currentTimeMillis()
        val signature = buildSignature(
            apiKey = credentials.apiKey,
            apiSecret = credentials.apiSecret,
            timestampMs = nowMs,
            method = "GET",
            pathWithQuery = pathWithQuery,
            body = "",
            accessToken = accessToken,
        )

        val conn = (URL("https://$host$pathWithQuery").openConnection() as HttpURLConnection).apply {
            requestMethod = "GET"
            connectTimeout = connectTimeoutMs
            readTimeout = readTimeoutMs
            useCaches = false
            setRequestProperty("client_id", credentials.apiKey)
            setRequestProperty("sign", signature)
            setRequestProperty("t", nowMs.toString())
            setRequestProperty("sign_method", "HMAC-SHA256")
            setRequestProperty("mode", "cors")
            if (accessToken == null) {
                setRequestProperty("secret", credentials.apiSecret)
            } else {
                setRequestProperty("access_token", accessToken)
            }
        }

        try {
            val code = conn.responseCode
            val stream = if (code in 200..299) conn.inputStream else conn.errorStream
            val bodyText = stream?.bufferedReader(Charsets.UTF_8)?.use { it.readText() }.orEmpty()
            if (bodyText.isBlank()) {
                throw IllegalStateException("Resposta vazia da Tuya Cloud (HTTP $code).")
            }
            val parsed = json.parseToJsonElement(bodyText) as? JsonObject
                ?: throw IllegalStateException("Resposta inválida da Tuya Cloud (HTTP $code).")
            return parsed
        } finally {
            conn.disconnect()
        }
    }

    companion object {
        private val LAMP_CATEGORIES = setOf("dj", "dd", "dc", "fwd", "xdd", "fsd", "gyd", "tyndj", "ykq")

        fun hostForRegion(region: String?): String = when (region?.trim()?.lowercase()) {
            "us", "az" -> "openapi.tuyaus.com"
            "us-e", "ue" -> "openapi-ueaz.tuyaus.com"
            "eu" -> "openapi.tuyaeu.com"
            "eu-w", "we" -> "openapi-weaz.tuyaeu.com"
            "in" -> "openapi.tuyain.com"
            "sg" -> "openapi-sg.iotbing.com"
            else -> "openapi.tuyacn.com"
        }

        fun buildSignature(
            apiKey: String,
            apiSecret: String,
            timestampMs: Long,
            method: String = "GET",
            pathWithQuery: String,
            body: String = "",
            accessToken: String? = null,
        ): String {
            val contentSha256 = TuyaCrypto.sha256(body.toByteArray(Charsets.UTF_8)).toHexLower()
            val normalizedPath = if (pathWithQuery.startsWith("/")) pathWithQuery else "/$pathWithQuery"
            val stringToSign = "${method.uppercase()}\n$contentSha256\n\n$normalizedPath"
            val payload = buildString {
                append(apiKey)
                if (!accessToken.isNullOrEmpty()) {
                    append(accessToken)
                }
                append(timestampMs)
                append(stringToSign)
            }
            return TuyaCrypto.hmacSha256(
                key = apiSecret.toByteArray(Charsets.UTF_8),
                data = payload.toByteArray(Charsets.UTF_8),
            ).toHexUpper()
        }

        fun parseCloudDeviceList(
            devices: List<JsonObject>,
            knownLampIds: Set<String> = emptySet(),
        ): List<LampConfig> {
            val byId = linkedMapOf<String, LampConfig>()
            for (obj in devices) {
                val devId = (obj.stringOrNull("id") ?: obj.stringOrNull("device_id")).orEmpty().trim()
                val localKey = (obj.stringOrNull("local_key") ?: obj.stringOrNull("key")).orEmpty().trim()
                if (devId.isBlank() || localKey.isBlank()) continue

                val category = obj.stringOrNull("category").orEmpty().trim().lowercase()
                if (category.isNotEmpty() && category !in LAMP_CATEGORIES && devId !in knownLampIds) {
                    continue
                }

                val name = obj.stringOrNull("name")?.trim().takeUnless { it.isNullOrBlank() } ?: devId
                val mac = obj.stringOrNull("mac").orEmpty().trim().lowercase()

                byId[devId] = LampConfig(
                    deviceId = devId,
                    name = name,
                    localKey = localKey,
                    ipAddress = "",
                    version = "3.3",
                    bulbType = "B",
                    mac = mac,
                    category = category.ifBlank { "dj" },
                )
            }
            return byId.values.toList()
        }

        private fun ByteArray.toHexLower(): String = joinToString("") { "%02x".format(it) }
        private fun ByteArray.toHexUpper(): String = joinToString("") { "%02X".format(it) }

        private fun JsonObject.stringOrNull(key: String): String? {
            val prim = this[key] as? JsonPrimitive ?: return null
            return if (prim.isString) prim.content else prim.content.takeIf { it != "null" }
        }

        private fun JsonObject.isSuccess(): Boolean =
            (this["success"] as? JsonPrimitive)?.booleanOrNull == true

        private fun JsonObject.errorMessage(): String {
            val code = stringOrNull("code")
            val msg = stringOrNull("msg") ?: stringOrNull("Error") ?: "erro desconhecido"
            return if (!code.isNullOrBlank()) "código $code: $msg" else msg
        }
    }
}
