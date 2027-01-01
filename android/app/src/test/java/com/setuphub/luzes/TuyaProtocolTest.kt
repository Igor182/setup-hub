package com.setuphub.luzes

import com.setuphub.luzes.data.ConfigParser
import com.setuphub.luzes.data.LampAction
import com.setuphub.luzes.data.LampState
import com.setuphub.luzes.tuya.TuyaCloudClient
import com.setuphub.luzes.tuya.TuyaProtocol
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class TuyaProtocolTest {
    private val localKey = "0123456789abcdef".toByteArray(Charsets.US_ASCII)
    private val localNonce = "1122334455667788".toByteArray(Charsets.US_ASCII)
    private val remoteNonce = "aabbccddeeff0011".toByteArray(Charsets.US_ASCII)
    private val iv12 = "0123456789ab".toByteArray(Charsets.US_ASCII)

    @Test
    fun `v3_3 control frame matches tinytuya wire bytes`() {
        val (cmd, payload) = TuyaProtocol.buildControlPayload(
            version = "3.3",
            deviceId = "dev123",
            dps = mapOf("20" to true),
            nowSeconds = 1700000000L,
        )
        assertEquals(TuyaProtocol.CMD_CONTROL, cmd)

        val frame = TuyaProtocol.encodeMessage(
            version = "3.3",
            seqNo = 1,
            cmd = cmd,
            rawPayload = payload,
            activeKey = localKey,
        )
        val expectedHex =
            "000055aa000000010000000700000067332e33000000000000000000000000d1" +
                "36205043d3aaf4a21fdd2b78ba3af8bcebef0e364fb8ebcd4fb9c2fbbe35c4f9" +
                "645c25b6fa8a9bfbe41e4dd4d1f330aff0e6f61920f317562c432996b107e296" +
                "6b9c62350422878a31183c31bbd4a3aef604340000aa55"
        assertEquals(expectedHex, frame.toHex())
    }

    @Test
    fun `v3_4 session key and control frame match tinytuya wire bytes`() {
        val sessKey = TuyaProtocol.deriveSessionKey("3.4", localKey, localNonce, remoteNonce)
        assertEquals("ff3f57f82806a73aeeb02be216b50382", sessKey.toHex())

        val (cmd, payload) = TuyaProtocol.buildControlPayload(
            version = "3.4",
            deviceId = "dev123",
            dps = mapOf("20" to true),
            nowSeconds = 1700000000L,
        )
        assertEquals(TuyaProtocol.CMD_CONTROL_NEW, cmd)

        val frame = TuyaProtocol.encodeMessage(
            version = "3.4",
            seqNo = 3,
            cmd = cmd,
            rawPayload = payload,
            activeKey = sessKey,
        )
        val expectedHex =
            "000055aa000000030000000d00000074487c03123af49b0628331d9fe58f4b44" +
                "2aa0c9d3b3232850e043ea0976fb13cb0531d10246f108989685d51a3a08e0ca" +
                "c514d0f785034265a419e7eff8f6210587020e8f6a34780028de53eb7f0b7553" +
                "3afc288007098829c8a7f754d1288af4c41c3237c9da5bf991a6ebec82a3f246" +
                "0000aa55"
        assertEquals(expectedHex, frame.toHex())

        val unpacked = TuyaProtocol.unpackFrame(frame, key = sessKey, hasRetCode = false)
        assertTrue(unpacked.checksumValid)
        val decodedText = TuyaProtocol.decodePayloadToText("3.4", unpacked.payload, sessKey)
        assertEquals("""{"protocol":5,"t":1700000000,"data":{"dps":{"20":true}}}""", decodedText)
    }

    @Test
    fun `v3_5 session key and 6699 gcm frame match tinytuya wire bytes`() {
        val sessKey = TuyaProtocol.deriveSessionKey("3.5", localKey, localNonce, remoteNonce)
        assertEquals("57f0b911a9a0171fb898cfe2c7916dad", sessKey.toHex())

        val (cmd, payload) = TuyaProtocol.buildControlPayload(
            version = "3.5",
            deviceId = "dev123",
            dps = mapOf("20" to true),
            nowSeconds = 1700000000L,
        )
        assertEquals(TuyaProtocol.CMD_CONTROL_NEW, cmd)

        val frame = TuyaProtocol.encodeMessage(
            version = "3.5",
            seqNo = 3,
            cmd = cmd,
            rawPayload = payload,
            activeKey = sessKey,
            iv12 = iv12,
        )
        val expectedHex =
            "000066990000000000030000000d00000063303132333435363738396162693f" +
                "88be1e78e4b5d3bb67ca6bf19fc9801dbac524c3db11f589143241b98f057068" +
                "61f001817db57c599d1c8efee69fda8925b7d97fbd53bcf470dc61755d2c4c04" +
                "dbf2888b947079850edd6ddbac9f6503947e3183e000009966"
        assertEquals(expectedHex, frame.toHex())

        val unpacked = TuyaProtocol.unpackFrame(frame, key = sessKey, hasRetCode = false)
        assertTrue(unpacked.checksumValid)
        val decodedText = TuyaProtocol.decodePayloadToText("3.5", unpacked.payload, sessKey)
        assertEquals("""{"protocol":5,"t":1700000000,"data":{"dps":{"20":true}}}""", decodedText)
    }

    @Test
    fun `udp broadcast decryption works for both 55AA and 6699 packets`() {
        val udp55 =
            ("000055aa00000000000000130000004c00000000d09766676f3369eb10b5e9f1" +
                "32fd802aa195dc3eb2f5855d683e63a9887a0a9c129ba32386f116d05cac8ce1" +
                "8a41e58887fec0b4c58aff5cb0ccff4efd23d33c338bcdac0000aa55").hexToBytes()
        val udp66 =
            ("000066990000000000000000001300000055303132333435363738396162042c" +
                "e52c1986e9abb3bec8436999f733293fda25acbd880b2851e6e71da00fd51b5e" +
                "87e12f672c220b94755854ddaae9b6860daec0103fead59a8eede0c8d0b5f817" +
                "43fee1853c863f00009966").hexToBytes()

        val expectedJson = """{"ip":"192.168.1.55","gwId":"dev123","version":"3.4"}"""
        assertEquals(expectedJson, TuyaProtocol.decryptUdpPacket(udp55))
        assertEquals(expectedJson, TuyaProtocol.decryptUdpPacket(udp66))
    }

    @Test
    fun `bulb dp helpers match smart_lamp and BulbDevice`() {
        val slide = TuyaProtocol.buildSlideSceneV2(sceneId = 6, speed = 75, brightness = 950, saturation = 1000)
        assertEquals(
            "064b4b02000003e803b6000000004b4b02003c03e803b6000000004b4b020078" +
                "03e803b6000000004b4b0200b403e803b6000000004b4b0200f003e803b60000" +
                "00004b4b02012c03e803b600000000",
            slide,
        )
        assertEquals("00b403e80320", TuyaProtocol.hsvToHexValue(0.5, 1.0, 0.8, "B"))
        assertEquals("00cccc00b4ffcc", TuyaProtocol.hsvToHexValue(0.5, 1.0, 0.8, "A"))

        val (dps, state) = TuyaProtocol.buildDpsForAction(
            action = LampAction(power = true, mode = "white", brightness = 800, colourTemp = 900),
            bulbType = "B",
            currentState = LampState(),
        )
        assertEquals(true, dps["20"])
        assertEquals("white", dps["21"])
        assertEquals(800, dps["22"])
        assertEquals(900, dps["23"])
        assertTrue(state.power)
    }

    @Test
    fun `config parser loads tinytuya devices and lighting-only scenes`() {
        val devicesJson = """
            [
              {"name": "Quarto", "id": "eb123456", "key": "0123456789abcdef", "ip": "192.168.1.40", "version": "3.4", "category": "dj"},
              {"name": "Tomada Ignorada", "id": "eb999999", "key": "fedcba9876543210", "ip": "192.168.1.41", "version": "3.3", "category": "cz"}
            ]
        """.trimIndent()
        val lamps = ConfigParser.parseDevicesJson(devicesJson)
        assertEquals(1, lamps.size)
        assertEquals("Quarto", lamps[0].name)
        assertEquals("3.4", lamps[0].version)

        val scenesJson = """
            {
              "scenes": [
                {
                  "id": "work_focus",
                  "name": "Trabalho / Foco",
                  "actions": {
                    "smart_lamp": { "power": true, "mode": "white", "brightness": 800, "colour_temp": 900 },
                    "tdagger_bora": { "power": true, "color": "#ffffff" },
                    "dualsense": { "preset": "off" }
                  }
                },
                {
                  "id": "pc_only",
                  "name": "Somente Teclado",
                  "actions": {
                    "tdagger_bora": { "power": true }
                  }
                }
              ]
            }
        """.trimIndent()
        val scenes = ConfigParser.parseScenesJson(scenesJson)
        assertEquals(1, scenes.size)
        assertEquals("work_focus", scenes[0].id)
        assertEquals(800, scenes[0].action.brightness)
        assertFalse(scenes[0].action.ignored)

        // Valida cena criada pelo usuário (RGB + brilho personalizado)
        val (rgbDps, rgbState) = TuyaProtocol.buildDpsForAction(
            action = LampAction(power = true, mode = "colour", color = "#00d4ff", brightness = 650),
            bulbType = "B",
            currentState = LampState(),
        )
        assertEquals(true, rgbDps["20"])
        assertEquals("colour", rgbDps["21"])
        assertTrue(rgbDps["24"] is String && (rgbDps["24"] as String).length == 12)
        assertEquals(650, rgbState.brightness)
    }

    @Test
    fun `tuya cloud signer and parsers match tinytuya cloud`() {
        assertEquals("openapi.tuyaus.com", TuyaCloudClient.hostForRegion("us"))
        assertEquals("openapi.tuyaeu.com", TuyaCloudClient.hostForRegion("EU"))
        assertEquals("openapi.tuyain.com", TuyaCloudClient.hostForRegion("in"))
        assertEquals("openapi-sg.iotbing.com", TuyaCloudClient.hostForRegion("sg"))
        assertEquals("openapi.tuyacn.com", TuyaCloudClient.hostForRegion("cn"))

        val tokenSig = TuyaCloudClient.buildSignature(
            apiKey = "my_api_key",
            apiSecret = "my_api_secret",
            timestampMs = 1700000000000L,
            method = "GET",
            pathWithQuery = "/v1.0/token?grant_type=1",
            body = "",
            accessToken = null,
        )
        assertEquals("3EC658AD969F5484433C1587B72D6AAFC993E9708E94C6E614C2994DE5EEF08D", tokenSig)

        val devicesSig = TuyaCloudClient.buildSignature(
            apiKey = "my_api_key",
            apiSecret = "my_api_secret",
            timestampMs = 1700000000000L,
            method = "GET",
            pathWithQuery = "/v1.0/users/uid123/devices",
            body = "",
            accessToken = "tok_abc",
        )
        assertEquals("19B95C2174564E6D93EAC4255CF45C399A3868E9FCE25B50A6EAD1E1DD914A4E", devicesSig)

        val creds = ConfigParser.parseTinyTuyaJson(
            """{"apiKey":"k123","apiSecret":"s456","apiRegion":"US","apiDeviceID":"dev_abc"}""",
        )
        assertTrue(creds.isConfigured)
        assertEquals("us", creds.apiRegion)
        assertEquals("k123", creds.apiKey)
        assertEquals("s456", creds.apiSecret)
        assertEquals("dev_abc", creds.apiDeviceId)

        val rawCloudList = listOf(
            Json.parseToJsonElement(
                """{"id":"lamp1","name":"Quarto - lâmpada","local_key":"NEW_KEY_12345678","category":"dj","mac":"AA:BB:CC"}""",
            ) as JsonObject,
            Json.parseToJsonElement(
                """{"id":"plug1","name":"Tomada","local_key":"PLUG_KEY_1234567","category":"cz"}""",
            ) as JsonObject,
        )
        val parsedLamps = TuyaCloudClient.parseCloudDeviceList(rawCloudList)
        assertEquals(1, parsedLamps.size)
        assertEquals("lamp1", parsedLamps[0].deviceId)
        assertEquals("NEW_KEY_12345678", parsedLamps[0].localKey)
        assertEquals("aa:bb:cc", parsedLamps[0].mac)
    }

    private fun ByteArray.toHex(): String = joinToString("") { "%02x".format(it) }

    private fun String.hexToBytes(): ByteArray =
        chunked(2).map { it.toInt(16).toByte() }.toByteArray()
}
