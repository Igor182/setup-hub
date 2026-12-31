package com.setuphub.luzes.tuya

import com.setuphub.luzes.data.LampAction
import com.setuphub.luzes.data.LampState
import com.setuphub.luzes.data.NativeDynamicScene
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.booleanOrNull
import kotlinx.serialization.json.intOrNull
import java.io.EOFException
import java.io.InputStream
import java.nio.ByteBuffer
import java.nio.ByteOrder
import kotlin.math.abs
import kotlin.math.max
import kotlin.math.min
import kotlin.math.roundToInt

object TuyaProtocol {
    const val PREFIX_55AA = 0x000055AA
    const val SUFFIX_55AA = 0x0000AA55
    const val PREFIX_6699 = 0x00006699
    const val SUFFIX_6699 = 0x00009966

    const val CMD_SESS_KEY_NEG_START = 0x03
    const val CMD_SESS_KEY_NEG_RESP = 0x04
    const val CMD_SESS_KEY_NEG_FINISH = 0x05
    const val CMD_CONTROL = 0x07
    const val CMD_STATUS = 0x08
    const val CMD_HEART_BEAT = 0x09
    const val CMD_DP_QUERY = 0x0A
    const val CMD_CONTROL_NEW = 0x0D
    const val CMD_DP_QUERY_NEW = 0x10
    const val CMD_UPDATEDPS = 0x12
    const val CMD_REQ_DEVINFO = 0x25

    const val MAX_PAYLOAD_LENGTH = 8192

    private val HEADER_PADDING = ByteArray(12) { 0 }
    val VERSION_33_HEADER: ByteArray = "3.3".toByteArray(Charsets.US_ASCII) + HEADER_PADDING
    val VERSION_34_HEADER: ByteArray = "3.4".toByteArray(Charsets.US_ASCII) + HEADER_PADDING
    val VERSION_35_HEADER: ByteArray = "3.5".toByteArray(Charsets.US_ASCII) + HEADER_PADDING

    private val NO_PROTOCOL_HEADER_CMDS = setOf(
        CMD_DP_QUERY,
        CMD_DP_QUERY_NEW,
        CMD_UPDATEDPS,
        CMD_HEART_BEAT,
        CMD_SESS_KEY_NEG_START,
        CMD_SESS_KEY_NEG_RESP,
        CMD_SESS_KEY_NEG_FINISH,
    )

    private val json = Json {
        ignoreUnknownKeys = true
        isLenient = true
    }

    data class TuyaPacket(
        val prefix: Int,
        val seqNo: Int,
        val cmd: Int,
        val retCode: Int,
        val payload: ByteArray,
        val checksumValid: Boolean,
    )

    fun versionHeaderFor(version: String): ByteArray = when {
        version.startsWith("3.5") -> VERSION_35_HEADER
        version.startsWith("3.4") -> VERSION_34_HEADER
        else -> VERSION_33_HEADER
    }

    fun versionBytesFor(version: String): ByteArray = when {
        version.startsWith("3.5") -> "3.5".toByteArray(Charsets.US_ASCII)
        version.startsWith("3.4") -> "3.4".toByteArray(Charsets.US_ASCII)
        else -> "3.3".toByteArray(Charsets.US_ASCII)
    }

    /**
     * Empacota frame `0x000055AA` (usado em v3.3 com CRC32 e v3.4 com HMAC-SHA256).
     */
    fun pack55AA(
        seqNo: Int,
        cmd: Int,
        payload: ByteArray,
        hmacKey: ByteArray? = null,
    ): ByteArray {
        val endLen = if (hmacKey != null) 36 else 8
        val msgLen = payload.size + endLen
        val buf = ByteBuffer.allocate(16 + msgLen).order(ByteOrder.BIG_ENDIAN)
        buf.putInt(PREFIX_55AA)
        buf.putInt(seqNo)
        buf.putInt(cmd)
        buf.putInt(msgLen)
        buf.put(payload)

        val raw = buf.array()
        val bodyEnd = 16 + payload.size
        if (hmacKey != null) {
            val hmac = TuyaCrypto.hmacSha256(hmacKey, raw, 0, bodyEnd)
            buf.put(hmac)
        } else {
            val crc = TuyaCrypto.crc32(raw, 0, bodyEnd)
            buf.putInt(crc)
        }
        buf.putInt(SUFFIX_55AA)
        return raw
    }

    /**
     * Empacota frame `0x00006699` (usado em v3.5 com AES-128-GCM).
     */
    fun pack6699(
        seqNo: Int,
        cmd: Int,
        plaintextPayload: ByteArray,
        key: ByteArray,
        iv12: ByteArray = TuyaCrypto.randomBytes(12),
    ): ByteArray {
        // length = 12 (IV) + plaintext.size + 16 (GCM tag)
        val msgLen = 12 + plaintextPayload.size + 16
        val header = ByteBuffer.allocate(18).order(ByteOrder.BIG_ENDIAN).apply {
            putInt(PREFIX_6699)
            putShort(0) // unknown / seq high
            putInt(seqNo)
            putInt(cmd)
            putInt(msgLen)
        }.array()

        val aad = header.copyOfRange(4, 18)
        val encryptedAndTag = TuyaCrypto.aesGcmEncrypt(key, iv12, plaintextPayload, aad)

        val out = ByteBuffer.allocate(18 + iv12.size + encryptedAndTag.size + 4).order(ByteOrder.BIG_ENDIAN)
        out.put(header)
        out.put(iv12)
        out.put(encryptedAndTag)
        out.putInt(SUFFIX_6699)
        return out.array()
    }

    /**
     * Codifica uma mensagem para envio sobre TCP de acordo com a versão (`3.3`, `3.4`, `3.5`).
     */
    fun encodeMessage(
        version: String,
        seqNo: Int,
        cmd: Int,
        rawPayload: ByteArray,
        activeKey: ByteArray,
        iv12: ByteArray? = null,
    ): ByteArray {
        val addHeader = cmd !in NO_PROTOCOL_HEADER_CMDS
        val verHeader = versionHeaderFor(version)

        return when {
            version.startsWith("3.5") -> {
                val inner = if (addHeader) verHeader + rawPayload else rawPayload
                pack6699(
                    seqNo = seqNo,
                    cmd = cmd,
                    plaintextPayload = inner,
                    key = activeKey,
                    iv12 = iv12 ?: TuyaCrypto.randomBytes(12),
                )
            }
            version.startsWith("3.4") -> {
                val inner = if (addHeader) verHeader + rawPayload else rawPayload
                val encrypted = TuyaCrypto.aesEcbEncrypt(activeKey, inner, pad = true)
                pack55AA(seqNo = seqNo, cmd = cmd, payload = encrypted, hmacKey = activeKey)
            }
            else -> {
                // v3.3: criptografa primeiro, depois prefixa header "3.3" + 12x0x00 fora da criptografia
                val encrypted = TuyaCrypto.aesEcbEncrypt(activeKey, rawPayload, pad = true)
                val body = if (addHeader) verHeader + encrypted else encrypted
                pack55AA(seqNo = seqNo, cmd = cmd, payload = body, hmacKey = null)
            }
        }
    }

    /**
     * Lê um frame completo (`0x55AA` ou `0x6699`) de um InputStream TCP.
     */
    fun readFrameFromStream(input: InputStream): ByteArray {
        val prefixBytes = readExact(input, 4)
        val prefix = ByteBuffer.wrap(prefixBytes).order(ByteOrder.BIG_ENDIAN).int
        return when (prefix) {
            PREFIX_55AA -> {
                val restHeader = readExact(input, 12)
                val length = ByteBuffer.wrap(restHeader, 8, 4).order(ByteOrder.BIG_ENDIAN).int
                if (length < 8 || length > MAX_PAYLOAD_LENGTH) {
                    throw IllegalStateException("Tamanho de frame 55AA inválido: $length")
                }
                val body = readExact(input, length)
                prefixBytes + restHeader + body
            }
            PREFIX_6699 -> {
                val restHeader = readExact(input, 14)
                val length = ByteBuffer.wrap(restHeader, 10, 4).order(ByteOrder.BIG_ENDIAN).int
                if (length < 28 || length > MAX_PAYLOAD_LENGTH) {
                    throw IllegalStateException("Tamanho de frame 6699 inválido: $length")
                }
                // Em 6699, o sufixo de 4 bytes fica fora de `length`
                val bodyAndSuffix = readExact(input, length + 4)
                prefixBytes + restHeader + bodyAndSuffix
            }
            else -> throw IllegalStateException(
                "Prefixo Tuya inválido: 0x${prefix.toUInt().toString(16).padStart(8, '0')}",
            )
        }
    }

    private fun readExact(input: InputStream, count: Int): ByteArray {
        val buf = ByteArray(count)
        var offset = 0
        while (offset < count) {
            val read = input.read(buf, offset, count - offset)
            if (read < 0) throw EOFException("Conexão encerrada antes de completar leitura ($offset/$count)")
            offset += read
        }
        return buf
    }

    /**
     * Desempacota frame `0x55AA` ou `0x6699` (para respostas TCP ou pacotes UDP).
     */
    fun unpackFrame(
        frame: ByteArray,
        key: ByteArray? = null,
        hasRetCode: Boolean? = true,
    ): TuyaPacket {
        require(frame.size >= 16) { "Frame Tuya muito curto (${frame.size} bytes)" }
        val bb = ByteBuffer.wrap(frame).order(ByteOrder.BIG_ENDIAN)
        val prefix = bb.int

        return when (prefix) {
            PREFIX_55AA -> {
                val seqNo = bb.int
                val cmd = bb.int
                val length = bb.int
                val totalLen = 16 + length
                require(frame.size >= totalLen) { "Frame 55AA incompleto: ${frame.size} < $totalLen" }

                val useHmac = key != null
                val endLen = if (useHmac) 36 else 8
                val retCodeLen = if (hasRetCode == false) 0 else 4
                require(length >= retCodeLen + endLen) { "Comprimento 55AA insuficiente: $length" }

                val retCode = if (retCodeLen == 4) {
                    ByteBuffer.wrap(frame, 16, 4).order(ByteOrder.BIG_ENDIAN).int
                } else {
                    0
                }

                val payloadStart = 16 + retCodeLen
                val payloadEnd = totalLen - endLen
                val payload = frame.copyOfRange(payloadStart, payloadEnd)

                val suffix = ByteBuffer.wrap(frame, totalLen - 4, 4).order(ByteOrder.BIG_ENDIAN).int
                val checksumValid = if (useHmac) {
                    val expectedHmac = frame.copyOfRange(payloadEnd, totalLen - 4)
                    val computed = TuyaCrypto.hmacSha256(key!!, frame, 0, payloadEnd)
                    suffix == SUFFIX_55AA && expectedHmac.contentEquals(computed)
                } else {
                    val expectedCrc = ByteBuffer.wrap(frame, payloadEnd, 4).order(ByteOrder.BIG_ENDIAN).int
                    val computed = TuyaCrypto.crc32(frame, 0, payloadEnd)
                    suffix == SUFFIX_55AA && expectedCrc == computed
                }

                TuyaPacket(prefix, seqNo, cmd, retCode, payload, checksumValid)
            }

            PREFIX_6699 -> {
                require(key != null) { "Chave AES obrigatória para desempacotar frame 6699" }
                require(frame.size >= 18 + 28 + 4) { "Frame 6699 muito curto (${frame.size} bytes)" }
                bb.short // unknown
                val seqNo = bb.int
                val cmd = bb.int
                val length = bb.int
                val totalLen = 18 + length + 4
                require(frame.size >= totalLen) { "Frame 6699 incompleto: ${frame.size} < $totalLen" }

                val suffix = ByteBuffer.wrap(frame, totalLen - 4, 4).order(ByteOrder.BIG_ENDIAN).int
                val aad = frame.copyOfRange(4, 18)
                val iv12 = frame.copyOfRange(18, 30)
                val ciphertextAndTag = frame.copyOfRange(30, 18 + length)

                val decrypted = TuyaCrypto.aesGcmDecrypt(key, iv12, ciphertextAndTag, aad)
                val stripRet = when (hasRetCode) {
                    true -> decrypted.size >= 4
                    false -> false
                    null -> decrypted.size >= 5 &&
                        decrypted[0] != '{'.code.toByte() &&
                        decrypted[4] == '{'.code.toByte()
                }
                val retCode = if (stripRet) {
                    ByteBuffer.wrap(decrypted, 0, 4).order(ByteOrder.BIG_ENDIAN).int
                } else {
                    0
                }
                val payload = if (stripRet) decrypted.copyOfRange(4, decrypted.size) else decrypted

                TuyaPacket(prefix, seqNo, cmd, retCode, payload, suffix == SUFFIX_6699)
            }

            else -> throw IllegalArgumentException("Prefixo desconhecido: 0x${prefix.toUInt().toString(16)}")
        }
    }

    /**
     * Decodifica o payload criptografado de uma resposta TCP de dados (`3.3`, `3.4`, `3.5`) para texto JSON.
     */
    fun decodePayloadToText(
        version: String,
        rawPayload: ByteArray,
        activeKey: ByteArray,
    ): String {
        if (rawPayload.isEmpty()) return ""
        val verBytes = versionBytesFor(version)
        val verHeaderLen = versionHeaderFor(version).size

        var data = rawPayload
        when {
            version.startsWith("3.5") -> {
                // Já descriptografado pelo AES-GCM em unpackFrame
                if (data.startsWithBytes(verBytes) && data.size >= verHeaderLen) {
                    data = data.copyOfRange(verHeaderLen, data.size)
                }
            }
            version.startsWith("3.4") -> {
                // Em v3.4 o header de versão fica DENTRO do AES-ECB
                data = TuyaCrypto.aesEcbDecrypt(activeKey, data, unpad = true)
                if (data.startsWithBytes(verBytes) && data.size >= verHeaderLen) {
                    data = data.copyOfRange(verHeaderLen, data.size)
                }
            }
            else -> {
                // Em v3.3 o header "3.3" + 12x0x00 pode vir FORA do AES-ECB
                if (data.startsWithBytes(verBytes) && data.size >= verHeaderLen) {
                    data = data.copyOfRange(verHeaderLen, data.size)
                }
                if (data.isNotEmpty() && data[0] != '{'.code.toByte()) {
                    data = TuyaCrypto.aesEcbDecrypt(activeKey, data, unpad = true)
                }
            }
        }
        return data.toString(Charsets.UTF_8).trimEnd('\u0000')
    }

    /**
     * Valida passo 2 da negociação de chave de sessão (v3.4 e v3.5) e retorna `(remoteNonce, finishPayload)`.
     */
    fun processSessionKeyStep2(
        version: String,
        packet: TuyaPacket,
        localKey: ByteArray,
        localNonce: ByteArray,
    ): Pair<ByteArray, ByteArray> {
        require(packet.cmd == CMD_SESS_KEY_NEG_RESP) {
            "Comando inesperado na negociação de sessão: ${packet.cmd}"
        }
        require(packet.checksumValid) {
            "Falha de integridade (HMAC/GCM) na negociação de sessão — verifique a local_key."
        }

        val payload = if (version.startsWith("3.4")) {
            TuyaCrypto.aesEcbDecrypt(localKey, packet.payload, unpad = true)
        } else {
            packet.payload
        }

        require(payload.size >= 48) {
            "Resposta da negociação de sessão muito curta (${payload.size} bytes)"
        }

        val remoteNonce = payload.copyOfRange(0, 16)
        val remoteHmac = payload.copyOfRange(16, 48)
        val expectedHmac = TuyaCrypto.hmacSha256(localKey, localNonce)
        if (!remoteHmac.contentEquals(expectedHmac)) {
            throw SecurityException("HMAC inválido na negociação de sessão — local_key incorreta.")
        }

        val rkeyHmac = TuyaCrypto.hmacSha256(localKey, remoteNonce)
        return remoteNonce to rkeyHmac
    }

    /**
     * Deriva a chave de sessão final para v3.4 (AES-ECB) ou v3.5 (AES-GCM).
     */
    fun deriveSessionKey(
        version: String,
        localKey: ByteArray,
        localNonce: ByteArray,
        remoteNonce: ByteArray,
    ): ByteArray {
        val xorNonce = ByteArray(16) { i ->
            (localNonce[i].toInt() xor remoteNonce[i].toInt()).toByte()
        }
        return if (version.startsWith("3.5")) {
            val iv12 = localNonce.copyOfRange(0, 12)
            // AES-GCM sem AAD; os primeiros 16 bytes do output são o ciphertext (excluindo tag de 16 bytes)
            TuyaCrypto.aesGcmEncrypt(localKey, iv12, xorNonce, aad = null).copyOfRange(0, 16)
        } else {
            TuyaCrypto.aesEcbEncrypt(localKey, xorNonce, pad = false)
        }
    }

    /**
     * Monta o comando e payload JSON para consulta de status (`DP_QUERY` / `DP_QUERY_NEW`).
     */
    fun buildStatusQueryPayload(
        version: String,
        deviceId: String,
        nowSeconds: Long = System.currentTimeMillis() / 1000L,
    ): Pair<Int, ByteArray> {
        return if (version.startsWith("3.4") || version.startsWith("3.5")) {
            CMD_DP_QUERY_NEW to "{}".toByteArray(Charsets.UTF_8)
        } else {
            val body = """{"gwId":"$deviceId","devId":"$deviceId","uid":"$deviceId","t":"$nowSeconds"}"""
            CMD_DP_QUERY to body.toByteArray(Charsets.UTF_8)
        }
    }

    /**
     * Monta o comando e payload JSON para envio de DPs (`CONTROL` / `CONTROL_NEW`).
     */
    fun buildControlPayload(
        version: String,
        deviceId: String,
        dps: Map<String, Any>,
        nowSeconds: Long = System.currentTimeMillis() / 1000L,
    ): Pair<Int, ByteArray> {
        val dpsJson = serializeDpsJson(dps)
        return if (version.startsWith("3.4") || version.startsWith("3.5")) {
            val body = """{"protocol":5,"t":$nowSeconds,"data":{"dps":$dpsJson}}"""
            CMD_CONTROL_NEW to body.toByteArray(Charsets.UTF_8)
        } else {
            val body = """{"devId":"$deviceId","uid":"$deviceId","t":"$nowSeconds","dps":$dpsJson}"""
            CMD_CONTROL to body.toByteArray(Charsets.UTF_8)
        }
    }

    fun serializeDpsJson(dps: Map<String, Any>): String {
        val entries = dps.entries.joinToString(",") { (k, v) ->
            val encodedVal = when (v) {
                is Boolean -> if (v) "true" else "false"
                is Number -> v.toString()
                is String -> "\"${escapeJson(v)}\""
                else -> "\"${escapeJson(v.toString())}\""
            }
            "\"${escapeJson(k)}\":$encodedVal"
        }
        return "{$entries}"
    }

    private fun escapeJson(s: String): String =
        s.replace("\\", "\\\\").replace("\"", "\\\"")

    /**
     * Extrai mapa `dps` da resposta JSON Tuya (suporta tanto `{"dps":{...}}` quanto `{"data":{"dps":{...}}}`).
     */
    fun parseDpsFromJson(jsonText: String): Map<String, JsonElement> {
        if (jsonText.isBlank()) return emptyMap()
        val obj = runCatching { json.parseToJsonElement(jsonText) as? JsonObject }.getOrNull() ?: return emptyMap()
        val directDps = obj["dps"] as? JsonObject
        if (directDps != null) return directDps
        val nestedDps = (obj["data"] as? JsonObject)?.get("dps") as? JsonObject
        if (nestedDps != null) return nestedDps
        return emptyMap()
    }

    /**
     * Aplica DPs recebidos da lâmpada ao estado atual exibido na UI.
     */
    fun applyDpsToState(current: LampState, dps: Map<String, JsonElement>, bulbType: String = "B"): LampState {
        if (dps.isEmpty()) return current
        var next = current

        val powerEl = (dps["20"] ?: dps["1"]) as? JsonPrimitive
        powerEl?.booleanOrNull?.let { next = next.copy(power = it) }

        val modeEl = (dps["21"] ?: dps["2"]) as? JsonPrimitive
        modeEl?.content?.takeIf { it.isNotBlank() && modeEl.isString }?.let { rawMode ->
            val normalizedMode = when {
                rawMode.startsWith("scene") -> "scene"
                rawMode == "colour" || rawMode == "color" -> "colour"
                else -> "white"
            }
            next = next.copy(mode = normalizedMode)
        }

        val brightEl = (if (bulbType == "C") dps["2"] else (dps["22"] ?: dps["3"])) as? JsonPrimitive
        brightEl?.intOrNull?.let { rawBright ->
            val scaled = if ((bulbType == "A" || bulbType == "C") && dps["22"] == null) {
                ((rawBright.coerceIn(25, 255) - 25) / 230.0 * 990.0 + 10.0).roundToInt().coerceIn(10, 1000)
            } else {
                rawBright.coerceIn(10, 1000)
            }
            next = next.copy(brightness = scaled)
        }

        val tempEl = (dps["23"] ?: dps["4"]) as? JsonPrimitive
        tempEl?.intOrNull?.let { rawTemp ->
            val scaled = if (bulbType == "A" && dps["23"] == null) {
                (rawTemp.coerceIn(0, 255) / 255.0 * 1000.0).roundToInt().coerceIn(0, 1000)
            } else {
                rawTemp.coerceIn(0, 1000)
            }
            next = next.copy(colourTemp = scaled)
        }

        val colorEl = (dps["24"] ?: dps["5"]) as? JsonPrimitive
        colorEl?.content?.takeIf { colorEl.isString }?.let { hexVal ->
            decodeColourHexToRgbHex(hexVal)?.let { (rgbHex, sat, bri) ->
                next = next.copy(colorHex = rgbHex, saturation = sat)
                if (next.mode == "colour") {
                    next = next.copy(brightness = bri)
                }
            }
        }

        return next
    }

    /**
     * Decodifica pacote broadcast UDP (portas 6666/6667) — suporta texto puro, v3.3/v3.4 (55AA) e v3.5 (6699).
     */
    fun decryptUdpPacket(packet: ByteArray): String? {
        if (packet.isEmpty()) return null
        val prefix = if (packet.size >= 4) {
            ByteBuffer.wrap(packet, 0, 4).order(ByteOrder.BIG_ENDIAN).int
        } else {
            0
        }

        return runCatching {
            when (prefix) {
                PREFIX_55AA -> {
                    val unpacked = unpackFrame(packet, key = null, hasRetCode = true)
                    val p = unpacked.payload
                    if (p.isNotEmpty() && p.first() == '{'.code.toByte() && p.last() == '}'.code.toByte()) {
                        p.toString(Charsets.UTF_8)
                    } else {
                        TuyaCrypto.aesEcbDecrypt(TuyaCrypto.UDP_KEY, p, unpad = true)
                            .toString(Charsets.UTF_8)
                    }
                }
                PREFIX_6699 -> {
                    val unpacked = unpackFrame(packet, key = TuyaCrypto.UDP_KEY, hasRetCode = null)
                    unpacked.payload.toString(Charsets.UTF_8).trimEnd('\u0000')
                }
                else -> {
                    if (packet.first() == '{'.code.toByte()) {
                        packet.toString(Charsets.UTF_8)
                    } else {
                        TuyaCrypto.aesEcbDecrypt(TuyaCrypto.UDP_KEY, packet, unpad = true)
                            .toString(Charsets.UTF_8)
                    }
                }
            }
        }.getOrNull()?.trim()?.trimEnd('\u0000')
    }

    /**
     * Gera payload `scene_data_v2` (DP 25) idêntico a `build_tuya_slide_scene_v2` em `providers/smart_lamp.py`.
     */
    fun buildSlideSceneV2(
        sceneId: Int = 6,
        speed: Int = 75,
        brightness: Int = 1000,
        saturation: Int = 1000,
        hues: List<Int> = listOf(0, 60, 120, 180, 240, 300),
    ): String {
        val sid = sceneId.coerceIn(0, 255)
        val stepVal = speed.coerceIn(10, 100)
        val satVal = saturation.coerceIn(0, 1000)
        val valVal = brightness.coerceIn(10, 1000)
        val sb = StringBuilder()
        sb.append("%02x".format(sid))
        for (h in hues) {
            val hueVal = ((h % 360) + 360) % 360
            sb.append("%02x%02x02%04x%04x%04x00000000".format(stepVal, stepVal, hueVal, satVal, valVal))
        }
        return sb.toString()
    }

    fun parseColorRgb(hex: String): Triple<Int, Int, Int> {
        val cleaned = hex.trim().removePrefix("#")
        require(cleaned.length == 6) { "Cor HEX inválida: $hex" }
        return Triple(
            cleaned.substring(0, 2).toInt(16),
            cleaned.substring(2, 4).toInt(16),
            cleaned.substring(4, 6).toInt(16),
        )
    }

    /**
     * Converte RGB (0..255) para HSV com h, s, v em `0.0..1.0`.
     */
    fun rgbToHsv(r: Int, g: Int, b: Int): Triple<Double, Double, Double> {
        val rf = r.coerceIn(0, 255) / 255.0
        val gf = g.coerceIn(0, 255) / 255.0
        val bf = b.coerceIn(0, 255) / 255.0
        val maxC = max(rf, max(gf, bf))
        val minC = min(rf, min(gf, bf))
        val delta = maxC - minC

        val h = when {
            delta == 0.0 -> 0.0
            maxC == rf -> (((gf - bf) / delta) % 6.0) / 6.0
            maxC == gf -> (((bf - rf) / delta) + 2.0) / 6.0
            else -> (((rf - gf) / delta) + 4.0) / 6.0
        }.let { if (it < 0.0) it + 1.0 else it }

        val s = if (maxC == 0.0) 0.0 else delta / maxC
        return Triple(h, s, maxC)
    }

    fun hsvToRgb(h: Double, s: Double, v: Double): Triple<Int, Int, Int> {
        val hf = ((h % 1.0) + 1.0) % 1.0
        val sf = s.coerceIn(0.0, 1.0)
        val vf = v.coerceIn(0.0, 1.0)
        val c = vf * sf
        val x = c * (1.0 - abs((hf * 6.0) % 2.0 - 1.0))
        val m = vf - c
        val (rf, gf, bf) = when ((hf * 6.0).toInt()) {
            0 -> Triple(c, x, 0.0)
            1 -> Triple(x, c, 0.0)
            2 -> Triple(0.0, c, x)
            3 -> Triple(0.0, x, c)
            4 -> Triple(x, 0.0, c)
            else -> Triple(c, 0.0, x)
        }
        return Triple(
            ((rf + m) * 255.0).roundToInt().coerceIn(0, 255),
            ((gf + m) * 255.0).roundToInt().coerceIn(0, 255),
            ((bf + m) * 255.0).roundToInt().coerceIn(0, 255),
        )
    }

    /**
     * Formata cor para lâmpada Tipo B (`hsv16`: `hhhhssssvvvv`) ou Tipo A (`rgb8`: `rrggbbhhhhssvv`).
     */
    fun hsvToHexValue(h: Double, s: Double, v: Double, bulbType: String): String {
        val hf = h.coerceIn(0.0, 1.0)
        val sf = s.coerceIn(0.0, 1.0)
        val vf = v.coerceIn(0.0, 1.0)
        return if (bulbType == "A") {
            val (r, g, b) = hsvToRgb(hf, sf, vf)
            "%02x%02x%02x%04x%02x%02x".format(
                r, g, b,
                (hf * 360.0).toInt().coerceIn(0, 360),
                (sf * 255.0).toInt().coerceIn(0, 255),
                (vf * 255.0).toInt().coerceIn(0, 255),
            )
        } else {
            "%04x%04x%04x".format(
                (hf * 360.0).toInt().coerceIn(0, 360),
                (sf * 1000.0).toInt().coerceIn(0, 1000),
                (vf * 1000.0).toInt().coerceIn(0, 1000),
            )
        }
    }

    private fun decodeColourHexToRgbHex(rawHex: String): Triple<String, Int, Int>? {
        return runCatching {
            when (rawHex.length) {
                12 -> {
                    // hsv16: hhhh ssss vvvv
                    val h = rawHex.substring(0, 4).toInt(16).coerceIn(0, 360) / 360.0
                    val s = rawHex.substring(4, 8).toInt(16).coerceIn(0, 1000)
                    val v = rawHex.substring(8, 12).toInt(16).coerceIn(10, 1000)
                    val (r, g, b) = hsvToRgb(h, s / 1000.0, 1.0)
                    Triple("#%02x%02x%02x".format(r, g, b), s, v)
                }
                14 -> {
                    // rgb8: rrggbbhhhhssvv
                    val r = rawHex.substring(0, 2).toInt(16)
                    val g = rawHex.substring(2, 4).toInt(16)
                    val b = rawHex.substring(4, 6).toInt(16)
                    val s = (rawHex.substring(10, 12).toInt(16) / 255.0 * 1000.0).roundToInt()
                    val v = (rawHex.substring(12, 14).toInt(16) / 255.0 * 1000.0).roundToInt().coerceIn(10, 1000)
                    Triple("#%02x%02x%02x".format(r, g, b), s, v)
                }
                else -> null
            }
        }.getOrNull()
    }

    /**
     * Traduz uma [LampAction] de alto nível em mapa de DPs Tuya e estado otimista atualizado.
     */
    fun buildDpsForAction(
        action: LampAction,
        bulbType: String,
        currentState: LampState,
    ): Pair<Map<String, Any>, LampState> {
        val isTypeA = bulbType == "A"
        val isTypeC = bulbType == "C"
        val powerDp = if (isTypeA || isTypeC) "1" else "20"
        val modeDp = if (isTypeA) "2" else "21"
        val brightDp = when {
            isTypeA -> "3"
            isTypeC -> "2"
            else -> "22"
        }
        val tempDp = if (isTypeA) "4" else "23"
        val colourDp = if (isTypeA) "5" else "24"
        val sceneDp = "25"

        fun scaleBright(v: Int): Int {
            val clamped = v.coerceIn(10, 1000)
            return if (isTypeA || isTypeC) {
                (25 + (clamped - 10) / 990.0 * 230.0).roundToInt().coerceIn(25, 255)
            } else {
                clamped
            }
        }

        fun scaleTemp(v: Int): Int {
            val clamped = v.coerceIn(0, 1000)
            return if (isTypeA) {
                (clamped / 1000.0 * 255.0).roundToInt().coerceIn(0, 255)
            } else {
                clamped
            }
        }

        if (action.power == false) {
            return mapOf(powerDp to false) to currentState.copy(power = false)
        }

        val mode = action.mode?.trim()?.lowercase().orEmpty()
        val dps = linkedMapOf<String, Any>()

        // Apenas ligar sem outros parâmetros
        if (action.power == true && mode.isEmpty() &&
            action.brightness == null && action.colourTemp == null &&
            action.color == null && action.scene == null
        ) {
            dps[powerDp] = true
            return dps to currentState.copy(power = true)
        }

        // Modo Branco (Brilho + Temperatura)
        if (mode == "white" || (mode.isEmpty() && action.colourTemp != null)) {
            val bri = (action.brightness ?: currentState.brightness).coerceIn(10, 1000)
            val temp = (action.colourTemp ?: currentState.colourTemp).coerceIn(0, 1000)
            dps[powerDp] = true
            if (!isTypeC) {
                dps[modeDp] = "white"
                dps[tempDp] = scaleTemp(temp)
            }
            dps[brightDp] = scaleBright(bri)
            return dps to currentState.copy(
                power = true,
                mode = "white",
                brightness = bri,
                colourTemp = temp,
            )
        }

        // Modo Cor RGB
        if (mode in setOf("colour", "color", "rgb") || (mode.isEmpty() && action.color != null)) {
            val hex = action.color ?: currentState.colorHex
            val (r, g, b) = parseColorRgb(hex)
            val (h, baseS, baseV) = rgbToHsv(r, g, b)
            val satDouble = action.saturation?.let { (it / 1000.0).coerceIn(0.0, 1.0) } ?: baseS
            val valDouble = action.brightness?.let { (it / 1000.0).coerceIn(0.01, 1.0) }
                ?: (currentState.brightness / 1000.0).coerceIn(0.01, 1.0).takeIf { baseV > 0.0 }
                ?: baseV.coerceAtLeast(0.01)

            val formattedHex = "#%02x%02x%02x".format(r, g, b)
            val briInt = (valDouble * 1000.0).roundToInt().coerceIn(10, 1000)
            val satInt = (satDouble * 1000.0).roundToInt().coerceIn(0, 1000)

            dps[powerDp] = true
            if (!isTypeC) {
                dps[modeDp] = "colour"
                dps[colourDp] = hsvToHexValue(h, satDouble, valDouble, bulbType)
            } else {
                dps[brightDp] = scaleBright(briInt)
            }

            return dps to currentState.copy(
                power = true,
                mode = "colour",
                colorHex = formattedHex,
                saturation = satInt,
                brightness = briInt,
            )
        }

        // Modo Dinâmico / Cena Nativa Tuya (DP 25)
        if (mode in setOf("scene", "slide") || action.scene != null) {
            val sceneDef = NativeDynamicScene.fromKey(action.scene ?: currentState.dynamicScene)
            val speed = (action.speed ?: currentState.slideSpeed).coerceIn(10, 100)
            val bri = (action.brightness ?: currentState.brightness).coerceIn(10, 1000)
            val sat = (action.saturation ?: currentState.saturation).coerceIn(0, 1000)

            dps[powerDp] = true
            if (isTypeA) {
                val idx = ((sceneDef.sceneId - 4).coerceIn(0, 3)) + 1
                dps[modeDp] = "scene_$idx"
            } else if (!isTypeC) {
                dps[modeDp] = "scene"
                dps[sceneDp] = buildSlideSceneV2(
                    sceneId = sceneDef.sceneId,
                    speed = speed,
                    brightness = bri,
                    saturation = sat,
                    hues = sceneDef.hues,
                )
            }

            return dps to currentState.copy(
                power = true,
                mode = "scene",
                dynamicScene = sceneDef.key,
                slideSpeed = speed,
                brightness = bri,
                saturation = sat,
            )
        }

        // Ajuste isolado de brilho preservando o modo atual
        if (action.brightness != null) {
            val bri = action.brightness.coerceIn(10, 1000)
            dps[powerDp] = true
            if (currentState.mode == "colour" && !isTypeC) {
                val (r, g, b) = parseColorRgb(currentState.colorHex)
                val (h, s, _) = rgbToHsv(r, g, b)
                dps[modeDp] = "colour"
                dps[colourDp] = hsvToHexValue(h, s, (bri / 1000.0).coerceIn(0.01, 1.0), bulbType)
            } else if (currentState.mode == "scene" && !isTypeA && !isTypeC) {
                val sceneDef = NativeDynamicScene.fromKey(currentState.dynamicScene)
                dps[modeDp] = "scene"
                dps[sceneDp] = buildSlideSceneV2(
                    sceneId = sceneDef.sceneId,
                    speed = currentState.slideSpeed,
                    brightness = bri,
                    saturation = currentState.saturation,
                    hues = sceneDef.hues,
                )
            } else {
                if (!isTypeC) dps[modeDp] = "white"
                dps[brightDp] = scaleBright(bri)
            }
            return dps to currentState.copy(power = true, brightness = bri)
        }

        dps[powerDp] = true
        return dps to currentState.copy(power = true)
    }

    private fun ByteArray.startsWithBytes(prefix: ByteArray): Boolean {
        if (size < prefix.size) return false
        for (i in prefix.indices) {
            if (this[i] != prefix[i]) return false
        }
        return true
    }
}
