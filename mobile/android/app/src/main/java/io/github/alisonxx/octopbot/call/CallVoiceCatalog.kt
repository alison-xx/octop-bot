package io.github.alisonxx.octopbot.call

import io.github.alisonxx.octopbot.net.ServerBackend
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock

/**
 * The server's voice list, kept for the call screen's big portrait and the chat's call cards. Loaded once per
 * server; the avatar URL always comes from each voice's `avatar` field.
 */
object CallVoiceCatalog {
    data class Catalog(val server: String, val voices: CallProtocol.Voices, val avatars: Map<String, String>)

    private val _catalog = MutableStateFlow<Catalog?>(null)
    val catalog: StateFlow<Catalog?> = _catalog
    private val lock = Mutex()

    /**
     * Fetches the list unless it is already here for [server] ([refresh] fetches anyway: a replaced portrait comes
     * with a new `?v=` in its URL); failures keep what is here for the next try.
     */
    suspend fun load(server: ServerBackend, refresh: Boolean = false): Catalog? = lock.withLock {
        if (!refresh) _catalog.value?.takeIf { it.server == server.baseUrl }?.let { return it }
        val voices = runCatching { server.callVoices() }.getOrNull() ?: return _catalog.value?.takeIf { it.server == server.baseUrl }
        put(server, voices)
    }

    /** A fresh list (the voice picker fetched one anyway). */
    fun put(server: ServerBackend, voices: CallProtocol.Voices): Catalog {
        val avatars = voices.voices.mapNotNull { voice -> voice.avatar?.let { voice.id to server.callAssetUrl(it) } }.toMap()
        return Catalog(server.baseUrl, voices, avatars).also { _catalog.value = it }
    }

    fun avatar(voice: String?): String? = voice?.let { _catalog.value?.avatars?.get(it) }

    fun voice(id: String?): CallProtocol.Voice? = id?.let { wanted -> _catalog.value?.voices?.voices?.firstOrNull { it.id == wanted } }
}
