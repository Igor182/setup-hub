package com.setuphub.luzes.data

import android.content.Context
import kotlinx.serialization.encodeToString
import kotlinx.serialization.json.Json
import java.io.File

class LocalStorage(context: Context) {
    private val appContext = context.applicationContext
    private val lampsFile = File(appContext.filesDir, "lamps_store.json")
    private val scenesFile = File(appContext.filesDir, "scenes_store.json")
    private val cloudFile = File(appContext.filesDir, "tuya_cloud_store.json")

    private val json = Json {
        prettyPrint = true
        ignoreUnknownKeys = true
        encodeDefaults = true
    }

    fun loadLamps(): List<LampConfig> {
        if (!lampsFile.exists()) return emptyList()
        return runCatching {
            json.decodeFromString<List<LampConfig>>(lampsFile.readText(Charsets.UTF_8))
        }.getOrDefault(emptyList())
    }

    fun saveLamps(lamps: List<LampConfig>) {
        lampsFile.writeText(json.encodeToString(lamps), Charsets.UTF_8)
    }

    fun loadScenes(): List<LightingScene> {
        if (!scenesFile.exists()) return ConfigParser.defaultScenes()
        val loaded = runCatching {
            json.decodeFromString<List<LightingScene>>(scenesFile.readText(Charsets.UTF_8))
        }.getOrNull()
        return if (loaded.isNullOrEmpty()) ConfigParser.defaultScenes() else loaded
    }

    fun saveScenes(scenes: List<LightingScene>) {
        scenesFile.writeText(json.encodeToString(scenes), Charsets.UTF_8)
    }

    fun resetScenesToDefault(): List<LightingScene> {
        val defaults = ConfigParser.defaultScenes()
        saveScenes(defaults)
        return defaults
    }

    fun loadCloudCredentials(): TuyaCloudCredentials {
        if (!cloudFile.exists()) return TuyaCloudCredentials()
        return runCatching {
            json.decodeFromString<TuyaCloudCredentials>(cloudFile.readText(Charsets.UTF_8))
        }.getOrDefault(TuyaCloudCredentials())
    }

    fun saveCloudCredentials(credentials: TuyaCloudCredentials) {
        cloudFile.writeText(json.encodeToString(credentials), Charsets.UTF_8)
    }

    fun clearCloudCredentials() {
        if (cloudFile.exists()) {
            cloudFile.delete()
        }
    }

    companion object {
        fun maskLocalKey(key: String): String {
            if (key.length <= 4) return "••••"
            return "${key.take(2)}••••••••${key.takeLast(2)}"
        }
    }
}
