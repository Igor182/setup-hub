package com.setuphub.luzes.tuya

import android.content.Context
import android.net.wifi.WifiManager
import com.setuphub.luzes.data.ConfigParser
import com.setuphub.luzes.data.DiscoveredTuyaDevice
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.async
import kotlinx.coroutines.coroutineScope
import kotlinx.coroutines.withContext
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import java.net.DatagramPacket
import java.net.DatagramSocket
import java.net.InetAddress
import java.net.InetSocketAddress
import java.net.SocketTimeoutException

/**
 * Descoberta local de lâmpadas Tuya via broadcast UDP nas portas 6666 (texto/v3.1)
 * e 6667 (criptografado v3.3/v3.4/v3.5), com sonda opcional na porta 7000 para dispositivos v3.5.
 */
class TuyaUdpDiscovery(private val context: Context) {
    private val json = Json {
        ignoreUnknownKeys = true
        isLenient = true
    }

    suspend fun scan(durationMs: Long = 3500L): List<DiscoveredTuyaDevice> = withContext(Dispatchers.IO) {
        val wifiManager = context.applicationContext.getSystemService(Context.WIFI_SERVICE) as? WifiManager
        val multicastLock = runCatching {
            wifiManager?.createMulticastLock("setup_hub_tuya_scan")?.apply {
                setReferenceCounted(false)
                acquire()
            }
        }.getOrNull()

        try {
            // Envia sonda v3.5 na porta 7000 em paralelo para acordar dispositivos v3.5
            sendV35Probe()

            val discovered = linkedMapOf<String, DiscoveredTuyaDevice>()
            coroutineScope {
                val p6666 = async { listenPort(6666, durationMs) }
                val p6667 = async { listenPort(6667, durationMs) }
                (p6666.await() + p6667.await()).forEach { dev ->
                    if (dev.deviceId.isNotBlank() && dev.ipAddress.isNotBlank()) {
                        discovered[dev.deviceId] = dev
                    }
                }
            }
            discovered.values.toList()
        } finally {
            runCatching { multicastLock?.release() }
        }
    }

    private fun sendV35Probe() {
        runCatching {
            val payload = """{"from":"app","ip":"255.255.255.255"}""".toByteArray(Charsets.UTF_8)
            val frame = TuyaProtocol.pack6699(
                seqNo = 1,
                cmd = TuyaProtocol.CMD_REQ_DEVINFO,
                plaintextPayload = payload,
                key = TuyaCrypto.UDP_KEY,
            )
            DatagramSocket().use { sock ->
                sock.broadcast = true
                val pkt = DatagramPacket(
                    frame,
                    frame.size,
                    InetAddress.getByName("255.255.255.255"),
                    7000,
                )
                sock.send(pkt)
            }
        }
    }

    private fun listenPort(port: Int, durationMs: Long): List<DiscoveredTuyaDevice> {
        val found = linkedMapOf<String, DiscoveredTuyaDevice>()
        val deadline = System.currentTimeMillis() + durationMs

        runCatching {
            DatagramSocket(null).use { socket ->
                socket.reuseAddress = true
                socket.broadcast = true
                socket.bind(InetSocketAddress(port))
                socket.soTimeout = 450

                val buffer = ByteArray(2048)
                while (System.currentTimeMillis() < deadline) {
                    val packet = DatagramPacket(buffer, buffer.size)
                    try {
                        socket.receive(packet)
                        val bytes = packet.data.copyOfRange(packet.offset, packet.offset + packet.length)
                        val senderIp = packet.address?.hostAddress.orEmpty()
                        parseBroadcast(bytes, senderIp)?.let { dev ->
                            found[dev.deviceId] = dev
                        }
                    } catch (_: SocketTimeoutException) {
                        // Continua até o fim da janela de scan
                    }
                }
            }
        }
        return found.values.toList()
    }

    private fun parseBroadcast(rawBytes: ByteArray, fallbackIp: String): DiscoveredTuyaDevice? {
        val text = TuyaProtocol.decryptUdpPacket(rawBytes) ?: return null
        val obj = runCatching { json.parseToJsonElement(text) as? JsonObject }.getOrNull() ?: return null
        val devId = (obj.str("gwId") ?: obj.str("id")).orEmpty().trim()
        val ip = (obj.str("ip")?.takeIf { it.isNotBlank() } ?: fallbackIp).trim()
        if (devId.isBlank() || ip.isBlank()) return null

        return DiscoveredTuyaDevice(
            deviceId = devId,
            ipAddress = ip,
            version = ConfigParser.normalizeProtocolVersion(obj.str("version")),
            productKey = obj.str("productKey").orEmpty(),
            mac = obj.str("mac").orEmpty().trim().lowercase(),
        )
    }

    private fun JsonObject.str(key: String): String? {
        val prim = this[key] as? JsonPrimitive ?: return null
        return if (prim.isString) prim.content else prim.content.takeIf { it != "null" }
    }
}
