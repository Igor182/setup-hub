package com.setuphub.luzes.tuya

import java.security.MessageDigest
import java.security.SecureRandom
import java.util.zip.CRC32
import javax.crypto.Cipher
import javax.crypto.Mac
import javax.crypto.spec.GCMParameterSpec
import javax.crypto.spec.SecretKeySpec

object TuyaCrypto {
    private val secureRandom = SecureRandom()

    val UDP_KEY: ByteArray = md5("yGAdlopoPVldABfn".toByteArray(Charsets.US_ASCII))

    fun randomBytes(size: Int): ByteArray = ByteArray(size).also { secureRandom.nextBytes(it) }

    fun md5(data: ByteArray): ByteArray =
        MessageDigest.getInstance("MD5").digest(data)

    fun sha256(data: ByteArray): ByteArray =
        MessageDigest.getInstance("SHA-256").digest(data)

    fun crc32(data: ByteArray, offset: Int = 0, length: Int = data.size - offset): Int {
        val crc = CRC32()
        crc.update(data, offset, length)
        return crc.value.toInt()
    }

    fun hmacSha256(key: ByteArray, data: ByteArray, offset: Int = 0, length: Int = data.size - offset): ByteArray {
        val mac = Mac.getInstance("HmacSHA256")
        mac.init(SecretKeySpec(key, "HmacSHA256"))
        mac.update(data, offset, length)
        return mac.doFinal()
    }

    fun aesEcbEncrypt(key: ByteArray, data: ByteArray, pad: Boolean = true): ByteArray {
        val input = if (pad) pkcs7Pad(data) else data
        val cipher = Cipher.getInstance("AES/ECB/NoPadding")
        cipher.init(Cipher.ENCRYPT_MODE, SecretKeySpec(key, "AES"))
        return cipher.doFinal(input)
    }

    fun aesEcbDecrypt(key: ByteArray, data: ByteArray, unpad: Boolean = true): ByteArray {
        require(data.isNotEmpty() && data.size % 16 == 0) {
            "Tamanho inválido para AES-ECB: ${data.size}"
        }
        val cipher = Cipher.getInstance("AES/ECB/NoPadding")
        cipher.init(Cipher.DECRYPT_MODE, SecretKeySpec(key, "AES"))
        val raw = cipher.doFinal(data)
        return if (unpad) pkcs7Unpad(raw) else raw
    }

    /**
     * Retorna `ciphertext + tag(16 bytes)`.
     */
    fun aesGcmEncrypt(
        key: ByteArray,
        iv12: ByteArray,
        plaintext: ByteArray,
        aad: ByteArray? = null,
    ): ByteArray {
        require(iv12.size == 12) { "IV GCM deve ter 12 bytes" }
        val cipher = Cipher.getInstance("AES/GCM/NoPadding")
        cipher.init(Cipher.ENCRYPT_MODE, SecretKeySpec(key, "AES"), GCMParameterSpec(128, iv12))
        if (aad != null && aad.isNotEmpty()) {
            cipher.updateAAD(aad)
        }
        return cipher.doFinal(plaintext)
    }

    /**
     * Recebe `ciphertext + tag(16 bytes)` concatenados e retorna o plaintext autenticado.
     */
    fun aesGcmDecrypt(
        key: ByteArray,
        iv12: ByteArray,
        ciphertextWithTag: ByteArray,
        aad: ByteArray? = null,
    ): ByteArray {
        require(iv12.size == 12) { "IV GCM deve ter 12 bytes" }
        require(ciphertextWithTag.size >= 16) { "Payload GCM muito curto" }
        val cipher = Cipher.getInstance("AES/GCM/NoPadding")
        cipher.init(Cipher.DECRYPT_MODE, SecretKeySpec(key, "AES"), GCMParameterSpec(128, iv12))
        if (aad != null && aad.isNotEmpty()) {
            cipher.updateAAD(aad)
        }
        return cipher.doFinal(ciphertextWithTag)
    }

    fun pkcs7Pad(data: ByteArray, blockSize: Int = 16): ByteArray {
        val padLen = blockSize - (data.size % blockSize)
        val out = ByteArray(data.size + padLen)
        System.arraycopy(data, 0, out, 0, data.size)
        for (i in data.size until out.size) {
            out[i] = padLen.toByte()
        }
        return out
    }

    fun pkcs7Unpad(data: ByteArray): ByteArray {
        if (data.isEmpty()) throw IllegalArgumentException("Bloco vazio ao remover padding PKCS7")
        val padLen = data.last().toInt() and 0xFF
        if (padLen < 1 || padLen > 16 || padLen > data.size) {
            throw IllegalArgumentException("Padding PKCS7 inválido: $padLen")
        }
        return data.copyOfRange(0, data.size - padLen)
    }
}
