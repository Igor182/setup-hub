package com.setuphub.luzes.tuya

import com.setuphub.luzes.data.ConnectionTestResult
import com.setuphub.luzes.data.LampConfig
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import kotlinx.serialization.json.JsonElement
import java.io.EOFException
import java.io.IOException
import java.net.ConnectException
import java.net.InetSocketAddress
import java.net.NoRouteToHostException
import java.net.Socket
import java.net.SocketTimeoutException
import java.net.UnknownHostException

/**
 * Cliente Tuya LAN direto via TCP porta 6668.
 *
 * Usa conexões efêmeras (abre e fecha a cada comando, timeout ~3s) para nunca disputar socket
 * com o Setup Hub do PC e responder rapidamente quando uma lâmpada estiver offline ou fora do Wi-Fi.
 */
class TuyaLanClient(
    private val port: Int = 6668,
    private val connectTimeoutMs: Int = 3000,
    private val readTimeoutMs: Int = 3000,
) {
    data class TuyaQueryResult(
        val dps: Map<String, JsonElement>,
        val rawJson: String,
        val latencyMs: Long,
    )

    suspend fun queryStatus(lamp: LampConfig): Result<TuyaQueryResult> = withContext(Dispatchers.IO) {
        runCatching {
            validateLamp(lamp)
            val start = System.currentTimeMillis()
            openSocket(lamp.ipAddress).use { socket ->
                val session = establishSession(socket, lamp)
                val (cmd, payload) = TuyaProtocol.buildStatusQueryPayload(lamp.version, lamp.deviceId)
                val packet = TuyaProtocol.encodeMessage(
                    version = lamp.version,
                    seqNo = session.nextSeq(),
                    cmd = cmd,
                    rawPayload = payload,
                    activeKey = session.activeKey,
                )
                socket.getOutputStream().apply {
                    write(packet)
                    flush()
                }

                val response = readMatchingResponse(socket, lamp, session, expectedCmd = cmd)
                val jsonText = TuyaProtocol.decodePayloadToText(lamp.version, response.payload, session.activeKey)
                val dps = TuyaProtocol.parseDpsFromJson(jsonText)
                val elapsed = (System.currentTimeMillis() - start).coerceAtLeast(1L)
                TuyaQueryResult(dps = dps, rawJson = jsonText, latencyMs = elapsed)
            }
        }.recoverCatching { throw mapFriendlyError(lamp, it) }
    }

    suspend fun sendDps(lamp: LampConfig, dps: Map<String, Any>): Result<Map<String, JsonElement>> =
        withContext(Dispatchers.IO) {
            runCatching {
                validateLamp(lamp)
                openSocket(lamp.ipAddress).use { socket ->
                    val session = establishSession(socket, lamp)
                    val (cmd, payload) = TuyaProtocol.buildControlPayload(lamp.version, lamp.deviceId, dps)
                    val packet = TuyaProtocol.encodeMessage(
                        version = lamp.version,
                        seqNo = session.nextSeq(),
                        cmd = cmd,
                        rawPayload = payload,
                        activeKey = session.activeKey,
                    )
                    socket.getOutputStream().apply {
                        write(packet)
                        flush()
                    }

                    // Lê confirmação breve (algumas lâmpadas confirmam com payload vazio ou STATUS)
                    socket.soTimeout = 700
                    val updatedDps = runCatching {
                        val frame = TuyaProtocol.readFrameFromStream(socket.getInputStream())
                        val unpackKey = if (lamp.protocolVersionFloat >= 3.4f) session.activeKey else null
                        val parsed = TuyaProtocol.unpackFrame(frame, key = unpackKey, hasRetCode = true)
                        if (parsed.payload.isNotEmpty()) {
                            val text = TuyaProtocol.decodePayloadToText(lamp.version, parsed.payload, session.activeKey)
                            TuyaProtocol.parseDpsFromJson(text)
                        } else {
                            emptyMap()
                        }
                    }.getOrDefault(emptyMap())

                    updatedDps
                }
            }.recoverCatching { throw mapFriendlyError(lamp, it) }
        }

    suspend fun testConnection(lamp: LampConfig): ConnectionTestResult {
        val result = queryStatus(lamp)
        return result.fold(
            onSuccess = { q ->
                val dpCount = q.dps.size
                val detail = if (dpCount > 0) {
                    "Conectado em ${q.latencyMs} ms ($dpCount DPs lidos)"
                } else {
                    "Conectado em ${q.latencyMs} ms (TCP 6668 OK)"
                }
                ConnectionTestResult(
                    deviceId = lamp.deviceId,
                    success = true,
                    latencyMs = q.latencyMs,
                    message = detail,
                )
            },
            onFailure = { err ->
                ConnectionTestResult(
                    deviceId = lamp.deviceId,
                    success = false,
                    latencyMs = 0L,
                    message = err.message ?: "Falha ao conectar na porta 6668",
                )
            },
        )
    }

    private class SessionContext(
        var activeKey: ByteArray,
        private var seq: Int = 1,
    ) {
        fun nextSeq(): Int = seq++
    }

    private fun validateLamp(lamp: LampConfig) {
        if (lamp.ipAddress.isBlank()) {
            throw IllegalStateException("IP não configurado — use Descobrir IPs ou edite em Configurações.")
        }
        val keyBytes = lamp.localKey.toByteArray(Charsets.UTF_8)
        if (keyBytes.size != 16) {
            throw IllegalStateException("local_key deve ter exatamente 16 caracteres (atual: ${keyBytes.size}).")
        }
    }

    private fun openSocket(ip: String): Socket {
        val socket = Socket()
        socket.tcpNoDelay = true
        socket.connect(InetSocketAddress(ip, port), connectTimeoutMs)
        socket.soTimeout = readTimeoutMs
        return socket
    }

    private fun establishSession(socket: Socket, lamp: LampConfig): SessionContext {
        val localKey = lamp.localKey.toByteArray(Charsets.UTF_8)
        val session = SessionContext(activeKey = localKey)

        if (lamp.protocolVersionFloat < 3.4f) {
            return session
        }

        val out = socket.getOutputStream()
        val input = socket.getInputStream()

        // Passo 1: SESS_KEY_NEG_START (0x03) com 16 bytes aleatórios
        val localNonce = TuyaCrypto.randomBytes(16)
        val step1Frame = TuyaProtocol.encodeMessage(
            version = lamp.version,
            seqNo = session.nextSeq(),
            cmd = TuyaProtocol.CMD_SESS_KEY_NEG_START,
            rawPayload = localNonce,
            activeKey = localKey,
        )
        out.write(step1Frame)
        out.flush()

        // Passo 2: Recebe SESS_KEY_NEG_RESP (0x04)
        val respFrame = TuyaProtocol.readFrameFromStream(input)
        val respPacket = TuyaProtocol.unpackFrame(respFrame, key = localKey, hasRetCode = true)
        val (remoteNonce, finishPayload) = TuyaProtocol.processSessionKeyStep2(
            version = lamp.version,
            packet = respPacket,
            localKey = localKey,
            localNonce = localNonce,
        )

        // Passo 3: Envia SESS_KEY_NEG_FINISH (0x05)
        val step3Frame = TuyaProtocol.encodeMessage(
            version = lamp.version,
            seqNo = session.nextSeq(),
            cmd = TuyaProtocol.CMD_SESS_KEY_NEG_FINISH,
            rawPayload = finishPayload,
            activeKey = localKey,
        )
        out.write(step3Frame)
        out.flush()

        // Finaliza derivando a chave de sessão temporária
        session.activeKey = TuyaProtocol.deriveSessionKey(
            version = lamp.version,
            localKey = localKey,
            localNonce = localNonce,
            remoteNonce = remoteNonce,
        )
        return session
    }

    private fun readMatchingResponse(
        socket: Socket,
        lamp: LampConfig,
        session: SessionContext,
        expectedCmd: Int,
    ): TuyaProtocol.TuyaPacket {
        val unpackKey = if (lamp.protocolVersionFloat >= 3.4f) session.activeKey else null
        var lastPacket: TuyaProtocol.TuyaPacket? = null
        repeat(3) {
            val frame = TuyaProtocol.readFrameFromStream(socket.getInputStream())
            val pkt = TuyaProtocol.unpackFrame(frame, key = unpackKey, hasRetCode = true)
            if (!pkt.checksumValid) {
                throw SecurityException("Checksum/HMAC inválido na resposta — verifique a local_key ou versão.")
            }
            lastPacket = pkt
            if (pkt.cmd == expectedCmd || pkt.cmd == TuyaProtocol.CMD_STATUS || pkt.payload.isNotEmpty()) {
                return pkt
            }
        }
        return lastPacket ?: throw IOException("Nenhuma resposta recebida da lâmpada.")
    }

    private fun mapFriendlyError(lamp: LampConfig, error: Throwable): Exception {
        val msg = when (error) {
            is SocketTimeoutException -> "Timeout (3s) em ${lamp.ipAddress}:$port — lâmpada offline ou fora do Wi-Fi"
            is ConnectException -> "Conexão recusada em ${lamp.ipAddress}:$port — verifique IP ou se outra sessão travou a lâmpada"
            is NoRouteToHostException -> "Sem rota para ${lamp.ipAddress} — conecte-se ao mesmo Wi-Fi das lâmpadas"
            is UnknownHostException -> "IP inválido: ${lamp.ipAddress}"
            is EOFException -> "Lâmpada encerrou a conexão — verifique versão (${lamp.version}) e local_key"
            is SecurityException -> error.message ?: "Chave local_key rejeitada pela lâmpada"
            is javax.crypto.AEADBadTagException -> "Falha AES-GCM (v3.5) — local_key ou versão incorreta"
            is IllegalArgumentException -> "Falha ao decodificar resposta — verifique local_key e versão (${lamp.version})"
            is IllegalStateException -> error.message ?: "Configuração inválida da lâmpada"
            else -> error.message ?: "Erro de comunicação LAN (${error.javaClass.simpleName})"
        }
        return IOException(msg, error)
    }
}
