package io.github.alisonxx.octopbot.net

import io.github.alisonxx.octopbot.call.CallProtocol
import io.github.alisonxx.octopbot.device.DeviceToolbox
import io.github.alisonxx.octopbot.device.HealthCheckins
import io.github.alisonxx.octopbot.model.HitlRequest
import io.github.alisonxx.octopbot.model.BotProfile
import io.github.alisonxx.octopbot.model.ChatMessage
import io.github.alisonxx.octopbot.model.ConversationSummary
import io.github.alisonxx.octopbot.model.DirectoryLayout
import io.github.alisonxx.octopbot.model.GroupDraft
import io.github.alisonxx.octopbot.model.GroupActivity
import io.github.alisonxx.octopbot.model.GroupGoal
import io.github.alisonxx.octopbot.model.GroupMembers
import io.github.alisonxx.octopbot.model.GroupMessage
import io.github.alisonxx.octopbot.model.GroupSummary
import io.github.alisonxx.octopbot.model.HitlDecision
import io.github.alisonxx.octopbot.model.ImageAttachment
import io.github.alisonxx.octopbot.model.Look
import io.github.alisonxx.octopbot.model.ModelOption
import io.github.alisonxx.octopbot.model.StreamEvent
import io.github.alisonxx.octopbot.model.VoiceSupport
import io.github.alisonxx.octopbot.store.AppStore
import io.github.alisonxx.octopbot.store.ServerSession
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.channels.Channel
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.channelFlow
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import kotlinx.serialization.json.putJsonArray
import okhttp3.HttpUrl
import okhttp3.HttpUrl.Companion.toHttpUrl
import okhttp3.Interceptor
import okhttp3.MultipartBody
import okhttp3.OkHttpClient
import okhttp3.RequestBody
import okhttp3.Response
import okhttp3.WebSocket
import okhttp3.WebSocketListener
import java.net.URLEncoder
import java.util.UUID
import java.util.concurrent.ConcurrentHashMap
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.booleanOrNull
import io.github.alisonxx.octopbot.notify.ServerNotifications
import io.github.alisonxx.octopbot.BuildConfig
import android.os.Build

/** A self-hosted Octop Bot server (NAS / Docker web build): its Bots, tools, memory and groups. */
class ServerBackend(
    initialSession: ServerSession,
    private val store: AppStore,
) : ChatBackend, CreditAccount {
    @Volatile private var session = initialSession
    override var signupCredits: Double? = null
    override val signupExpiryDay get() = session.signupExpiryDay
    private val background = CoroutineScope(SupervisorJob() + Dispatchers.IO)
    private val sockets = ConcurrentHashMap<String, WebSocket>()
    private var voice: VoiceSupport? = null
    @Volatile private var labelCache: Map<String, String>? = null
    private var directory: List<BotProfile> = emptyList()

    override val definesBotsLocally = false
    override val supportsGroups = true
    /** The person's display name; never a username (`sso_…`, `owner`, `local`). */
    override val accountName: String? get() = ServerProtocol.personName(session.displayName)
    /** The full server address, e.g. `http://10.0.2.2:18790`. */
    val baseUrl: String get() = session.baseUrl
    // Older encrypted sessions have no cache owner. Give the restored session a fresh namespace.
    val attachmentScope = session.baseUrl + "\u0000" + requireNotNull(session.attachmentCacheId)
    /** Octop Bot cloud: Lynxce sign-in, and the server keeps the Lynxce wallet. */
    val isCloud: Boolean get() = session.cloud
    /** The signed-in user on this server, for choices kept per account (health check-ins). */
    val accountKey: String get() = HealthCheckins.accountKey(session.baseUrl, session.token, session.displayName)
    /** host, plus the port when it isn't the scheme's default (e.g. `10.0.2.2:18790`). */
    override val connectionLabel: String
        get() = session.baseUrl.toHttpUrl().let { url ->
            if (url.port == HttpUrl.defaultPort(url.scheme)) url.host else "${url.host}:${url.port}"
        }

    /** Sends the bearer token and adopts renewed tokens (there is no refresh endpoint). */
    private val client: OkHttpClient = Http.client.newBuilder().addInterceptor(Interceptor { chain ->
        val response = chain.proceed(chain.request().newBuilder().header("Authorization", "Bearer ${session.token}").build())
        adoptRenewedToken(response)
        response
    }).build()
    private val slowClient = client.withReadTimeout(900)

    private val renewalLock = Mutex()

    private fun adoptRenewedToken(response: Response) {
        val renewed = response.header("X-Octop-Access-Token")?.takeIf { it.isNotBlank() } ?: return
        val requested = response.request.header("Authorization") ?: return
        background.launch {
            renewalLock.withLock {
                val previous = session
                if (requested != "Bearer ${previous.token}" || previous.token == renewed) return@withLock
                val next = previous.copy(token = renewed)
                if (store.replaceServerSession(previous, next)) session = next
            }
        }
    }

    companion object {
        /**
         * Debug builds only: the origin of a stand-in server for the voice-call endpoints, read from
         * `filesDir/voice-call-base.txt` at launch (e.g. `http://10.0.2.2:18795`).
         */
        @Volatile var debugCallBase: String? = null

        /** `POST …/screen` waits for a cold start; the server stops waiting after 300 s and still answers. */
        const val SCREEN_SECONDS = 360L

        /** How this server signs its owner in. Octop Bot signs in with Lynxce accounts only. */
        sealed interface SignInMode {
            /** Bot web build owned (or about to be claimed) by a Lynxce account. */
            /** [cloud]: a multi-tenant server (Octop Bot cloud) where every Lynxce account has its own space. */
            data class Lynxce(val claimed: Boolean, val cloud: Boolean = false) : SignInMode
            /** Set up earlier with a local password: the first Lynxce sign-in also gives that password once. */
            data object Legacy : SignInMode
            /** No Lynxce sign-in (a plain Octop server, or an Octop Bot too old to have it). */
            data object Unsupported : SignInMode
            /** A company's enterprise space: members authorize with Lynxce in a browser. */
            data object Browser : SignInMode
            /** A private company deployment: accounts are the server's own (or its directory's). */
            data object Password : SignInMode
        }

        /** A password sign-in that still needs a second factor (an authenticator code or a recovery code). */
        class MfaChallenge(val token: String, val methods: List<String>)

        class Probe(val base: String, val mode: SignInMode)

        private suspend fun anonymous(base: String, method: String, path: String, body: JsonObject? = null): JsonObject {
            val request = Http.request(base + path).method(method, body?.let(Http::body)).build()
            return Http.client.newCall(request).await().use { response ->
                val text = withContext(Dispatchers.IO) { response.body.string() }
                if (!response.isSuccessful) throw ApiException.fromBody(response.code, text)
                Http.parse(text).asObject() ?: JsonObject(emptyMap())
            }
        }

        /** Without a typed scheme, try https first and fall back to http (LAN NAS boxes often lack TLS). */
        suspend fun probe(typed: String): Probe {
            val base = ServerProtocol.normalizeUrl(typed) ?: throw IllegalArgumentException(typed)
            return try {
                Probe(base, mode(base))
            } catch (error: ApiException) {
                if (error.kind != ApiException.Kind.Network || "://" in typed) throw error
                val plain = base.replaceFirst("https://", "http://")
                Probe(plain, mode(plain))
            }
        }

        private suspend fun mode(base: String): SignInMode {
            // Older servers have no server-info, or no `sign_in` in it.
            val info = runCatching { anonymous(base, "GET", "/api/octop-bot/server-info") }.getOrNull()
            if (EnterpriseLogin.isBrowserSignIn(info?.get("sign_in"))) return SignInMode.Browser
            val status = anonymous(base, "GET", "/api/setup/status")
            if (status.bool("lynxce_login") != true) {
                return if (EnterpriseLogin.isPasswordSignIn(info?.get("sign_in"))) SignInMode.Password else SignInMode.Unsupported
            }
            val identity = runCatching { anonymous(base, "GET", "/api/auth/lynxce/status") }.getOrNull()
            // Octop Bot cloud: every Lynxce account signs in to its own account, nothing to claim.
            if (identity?.bool("cloud") == true) return SignInMode.Lynxce(claimed = true, cloud = true)
            if (identity?.bool("legacy_owner") == true) return SignInMode.Legacy
            return SignInMode.Lynxce(claimed = identity?.bool("claimed") == true)
        }

        suspend fun signInWithLynxce(
            base: String,
            account: String,
            password: String,
            store: AppStore,
            localPassword: String? = null,
        ): ServerBackend {
            val body = buildJsonObject {
                put("account", account)
                put("password", password)
                put("locale", if (Http.isChinese()) "zh" else "en")
                if (!localPassword.isNullOrEmpty()) put("local_password", localPassword)
            }
            return finish(base, anonymous(base, "POST", "/api/auth/lynxce/login", body), store)
        }

        /** Ask the server to send its Lynxce owner a sign-in code (it relays to Lynxce and rate-limits). */
        suspend fun requestLynxceCode(base: String, target: String) {
            anonymous(base, "POST", "/api/auth/lynxce/code", ServerProtocol.lynxceCodeBody(target, Http.isChinese()))
        }

        /** Owner sign-in with a Lynxce code; works for Lynxce accounts that never set a password. */
        suspend fun signInWithLynxceCode(
            base: String,
            target: String,
            code: String,
            store: AppStore,
            localPassword: String? = null,
        ): ServerBackend {
            val body = ServerProtocol.lynxceCodeLoginBody(target, code, Http.isChinese(), localPassword)
            return finish(base, anonymous(base, "POST", "/api/auth/lynxce/code-login", body), store)
        }

        /** Sign in with an account of the server itself; null backend when a second factor is needed. */
        suspend fun signInWithPassword(base: String, username: String, password: String, store: AppStore): Pair<ServerBackend?, MfaChallenge?> {
            val body = anonymous(
                base,
                "POST",
                "/api/auth/login",
                buildJsonObject {
                    put("username", username)
                    put("password", password)
                },
            )
            if (body.bool("mfa_required") == true) {
                val token = body.str("mfa_token") ?: throw ApiException.badResponse()
                val methods = (body["methods"] as? JsonArray)?.mapNotNull { (it as? JsonPrimitive)?.content }.orEmpty()
                return null to MfaChallenge(token, methods)
            }
            return finish(base, body, store, username) to null
        }

        /** Second step of a password sign-in: six digits are an authenticator code, anything else a recovery code. */
        suspend fun verifyMfa(base: String, challenge: MfaChallenge, code: String, store: AppStore, username: String): ServerBackend {
            // Authenticator codes are often shown grouped ("123 456").
            val digits = code.filterNot(Char::isWhitespace)
            val totp = digits.length == 6 && digits.all(Char::isDigit) && "totp" in challenge.methods
            val body = buildJsonObject {
                put("mfa_token", challenge.token)
                put("method", if (totp) "totp" else "recovery")
                put("code", if (totp) digits else code.trim())
            }
            return finish(base, anonymous(base, "POST", "/api/auth/mfa/verify", body), store, username)
        }

        /** The one-time code the browser sign-in returned (valid 2 minutes, once). */
        suspend fun signInWithEnterpriseCode(base: String, code: String, store: AppStore): ServerBackend =
            finish(base, anonymous(base, "POST", "/api/auth/oidc/exchange", buildJsonObject { put("code", code) }), store)

        /** Is Octop Bot cloud up? Until it is, a Lynxce sign-in talks to Lynxce directly. */
        suspend fun lynxceCloudAvailable(): Boolean = runCatching {
            val request = Http.request(ServerProtocol.LYNXCE_CLOUD + "/api/octop-bot/server-info").get().build()
            Http.client.withReadTimeout(4).newCall(request).await().use { response ->
                response.isSuccessful &&
                    ServerProtocol.isCloudInfo(Http.parse(withContext(Dispatchers.IO) { response.body.string() }))
            }
        }.getOrDefault(false)

        /** [fallbackName]: a password sign-in's username, shown when the account has no display name. */
        private suspend fun finish(base: String, body: JsonObject, store: AppStore, fallbackName: String? = null): ServerBackend {
            val token = body.str("access_token") ?: throw ApiException.badResponse()
            val user = body.obj("user")
            // Only a display name is ever shown; without one the UI says "Lynxce user".
            val name = user?.str("display_name")?.trim()?.takeIf { it.isNotEmpty() } ?: fallbackName.orEmpty()
            // Octop Bot cloud says so in its sign-in response.
            val cloud = body.bool("cloud") == true
            val session = ServerSession(base, token, name, cloud, if (cloud) signupExpiryDayUTC(body) else null, attachmentCacheId = UUID.randomUUID().toString())
            store.setServerSession(session)
            return ServerBackend(session, store).also { it.signupCredits = if (session.cloud) newSignupCredits(body) else null }
        }
    }

    // Transport

    private fun url(path: String, query: Map<String, String> = emptyMap(), base: String = session.baseUrl): String =
        (base + path).toHttpUrl().newBuilder().apply {
            query.toSortedMap().forEach { (key, value) -> addQueryParameter(key, value) }
        }.build().toString()

    private suspend fun raw(
        method: String,
        path: String,
        query: Map<String, String> = emptyMap(),
        body: RequestBody? = null,
        http: OkHttpClient = client,
        base: String = session.baseUrl,
    ): ByteArray {
        // OkHttp requires a body for POST/PUT; endpoints without one take an empty JSON object.
        val payload = body ?: if (method == "POST" || method == "PUT") Http.body(JsonObject(emptyMap())) else null
        val request = Http.request(url(path, query, base)).method(method, payload).build()
        return http.newCall(request).await().use { response ->
            val bytes = withContext(Dispatchers.IO) { response.body.bytes() }
            if (!response.isSuccessful) throw ApiException.fromBody(response.code, bytes.decodeToString())
            bytes
        }
    }

    /** A JSON call for features kept outside this class (Settings → Models). */
    suspend fun call(method: String, path: String, body: JsonObject? = null): JsonElement =
        json(method, path, body = body?.let { Http.body(it) })

    private suspend fun json(
        method: String,
        path: String,
        query: Map<String, String> = emptyMap(),
        body: RequestBody? = null,
        http: OkHttpClient = client,
        base: String = session.baseUrl,
    ): JsonElement = Http.parse(raw(method, path, query, body, http, base).decodeToString())

    /** Friends and friend chats ([FriendsApi]); uploads get the slow client. */
    suspend fun friendsCall(method: String, path: String, query: Map<String, String> = emptyMap(), body: RequestBody? = null): JsonElement =
        json(method, path, query, body, if (body is MultipartBody) slowClient else client)

    /** Heartbeats arrive every few seconds; a silent minute and a half means the stream is gone. */
    private val streamClient = client.withReadTimeout(90)

    /** `GET path` as Server-Sent Events ([sseData]). */
    fun eventStream(path: String): Flow<String?> = streamClient.sseData(Http.request(url(path)).build())

    override suspend fun accountPhoto(): AccountPhoto? {
        if (isCloud) {
            runCatching { json("GET", "/api/octop-bot/cloud/account").asObject() }.getOrNull()?.let {
                return AccountPhoto.cloud(it)
            }
        }
        val me = json("GET", "/api/auth/me").asObject() ?: return null
        val photo = AccountPhoto.owner(me)
        val local = AccountPhoto.localAvatar(me) ?: return photo
        val bytes = runCatching {
            raw("GET", local.first, local.second, http = client.newBuilder().followRedirects(false).build())
        }.getOrNull()
        return photo.copy(localImage = bytes)
    }

    val isOfficialCloud: Boolean get() = isCloud && baseUrl.trimEnd('/') == ServerProtocol.LYNXCE_CLOUD.trimEnd('/')

    @Volatile private var verifiedHistoryOwner: String? = null

    suspend fun rememberedThread(bot: String): String? =
        if (isOfficialCloud) store.rememberedThread(legacyHistoryOwner(), bot) else null

    fun rememberThread(bot: String, thread: String?) {
        verifiedHistoryOwner?.let { store.rememberThread(it, bot, thread) }
    }

    suspend fun legacyHistoryOwner(): String {
        verifiedHistoryOwner?.let { return it }
        if (!isOfficialCloud) throw ApiException.badResponse()
        val profile = json("GET", "/api/octop-bot/cloud/account").asObject() ?: throw ApiException.badResponse()
        return profile.str("account_id")?.takeIf { it.isNotEmpty() && profile.bool("connected") == true }?.also { verifiedHistoryOwner = it }
            ?: throw ApiException.badResponse()
    }

    suspend fun restoreLegacyHistory(): Boolean = ServerProtocol.restoreLegacyPages { cursor ->
        call("POST", "/api/octop-bot/cloud/legacy-conversations/restore", buildJsonObject {
            cursor?.let { put("cursor", it) }
        }).asObject() ?: throw ApiException.badResponse()
    }

    // Lynxce wallet (Octop Bot cloud only)

    @Volatile private var walletAccount: String? = null

    override val walletKey: String? get() = walletAccount?.let { "cloud:$it" }

    override suspend fun balance(): Double {
        if (!isCloud) throw ApiException.badResponse()
        val wallet = json("GET", "/api/octop-bot/wallet", mapOf("source" to "cloud")).asObject()
        walletAccount = wallet?.str("account_id") ?: walletAccount
        return wallet?.double("credits") ?: throw ApiException.badResponse()
    }

    override suspend fun checkoutUrl(scenario: CreditScenario?): String {
        if (!isCloud) throw CheckoutRefused()
        val account = walletAccount ?: balance().let { walletAccount } ?: throw ApiException.badResponse()
        val link = json("POST", "/api/octop-bot/wallet/recharge", body = Http.body(ServerProtocol.rechargeBody(account, scenario?.need, scenario?.reason)))
        // Check it again here: only ever open Lynxce's own recharge page with a fresh ticket.
        return ServerProtocol.cloudCheckoutUrl(link) ?: throw CheckoutRefused()
    }

    /** Token use over the last 30 days, by Bot (`by_agent`) or by model (`by_model`). */
    suspend fun usage(granularity: String): ServerProtocol.UsageSummary =
        ServerProtocol.usage(json("GET", "/api/usage/summary", mapOf("window" to "last_30d", "granularity" to granularity)))
            ?: throw ApiException.badResponse()

    override suspend fun requestDeletion() {
        if (!isCloud) throw ApiException.badResponse()
        json("POST", "/api/octop-bot/account/delete")
    }

    /** Octop Bot cloud: a Bot's cloud computer. */
    suspend fun computerStatus(botId: String): ServerProtocol.ComputerStatus =
        ServerProtocol.computerStatus(json("GET", "/api/octop-bot/computers/" + segment(botId))) ?: throw ApiException.badResponse()

    suspend fun pauseComputer(botId: String): ServerProtocol.ComputerStatus =
        ServerProtocol.computerStatus(json("POST", "/api/octop-bot/computers/" + segment(botId) + "/pause"))
            ?: throw ApiException.badResponse()

    suspend fun setTakeover(botId: String, active: Boolean): ServerProtocol.ComputerStatus =
        ServerProtocol.computerStatus(
            json("POST", "/api/octop-bot/computers/" + segment(botId) + "/takeover", body = Http.body(buildJsonObject { put("active", active) })),
        ) ?: throw ApiException.badResponse()

    /** Front window and a small thumbnail of a running computer; null while it is off (never wakes it). */
    suspend fun glance(botId: String): ServerProtocol.Glance? = try {
        ServerProtocol.glance(json("GET", "/api/octop-bot/computers/" + segment(botId) + "/glance"))
    } catch (e: ApiException) {
        if (e.status == 404) null else throw e
    }

    /**
     * The screen page for a Bot's computer, with a fresh one-time ticket. Starts or resumes the computer and
     * waits until its desktop is up (a cold start can take minutes; the server gives up after 300 s). A Bot with
     * no computer yet gets [ApiException.COMPUTER_NOT_CREATED] unless [create] says the user asked for one.
     */
    suspend fun screenUrl(botId: String, control: Boolean, create: Boolean = false): String {
        val path = "/api/octop-bot/computers/" + segment(botId) + "/screen" + if (create) "?create=true" else ""
        val ticket = json("POST", path, http = client.withReadTimeout(SCREEN_SECONDS)).asObject()
        val wsPath = ticket?.str("ws_path")
        return wsPath?.let { ServerProtocol.screenPage(baseUrl, botId, it, ticket?.str("session"), control) }
            ?: throw ApiException.badResponse()
    }

    suspend fun keepScreenBound(page: String, botId: String) {
        val handle = page.toHttpUrl().queryParameter("session") ?: return
        var boundToken: String? = null
        while (true) {
            kotlinx.coroutines.delay(3_000)
            val current = session.token
            if (current == boundToken) continue
            try {
                raw("POST", "/api/octop-bot/computers/" + segment(botId) + "/screen/renew",
                    body = Http.body(buildJsonObject { put("session", handle) }))
                boundToken = current
            } catch (error: ApiException) {
                if (error.status in setOf(401, 403, 404)) return
            } catch (_: java.io.IOException) {
                // Retry on the next tick while this screen is open.
            }
        }
    }

    /** Octop Bot cloud: a short-lived object-store link for a file a Bot linked to. */
    suspend fun downloadLink(uri: String): String {
        val parsed = (session.baseUrl + uri).toHttpUrl()
        val query = (0 until parsed.querySize).associate { parsed.queryParameterName(it) to parsed.queryParameterValue(it).orEmpty() }
        val link = json("POST", parsed.encodedPath + "-link", query).asObject()?.str("url")
        // https, or plain http only when this server is itself http (no downgrade).
        return link?.takeIf { it.startsWith("https://") || it.startsWith(parsed.scheme + "://") }
            ?: throw ApiException.badResponse()
    }

    /** A file's size from `HEAD` on its download URL; null when unknown (older servers answer 405). */
    suspend fun fileSize(uri: String): Long? = runCatching {
        val request = Http.request(session.baseUrl + uri).head().build()
        client.newCall(request).await().use { response ->
            if (response.isSuccessful) response.header("Content-Length")?.toLongOrNull() else null
        }
    }.getOrNull()

    /**
     * Downloads a file a Bot sent ([uri] is server-relative) into [target]. On Octop Bot cloud a workspace file
     * comes from the object store through a short-lived link; otherwise it is fetched with this session.
     */
    suspend fun downloadFile(uri: String, target: java.io.File) {
        val request = if (isCloud && ServerProtocol.isWorkspaceDownload(uri)) {
            Http.request(downloadLink(uri)).header("Accept", "*/*").build() to Http.client.withReadTimeout(300)
        } else {
            Http.request(session.baseUrl + uri).header("Accept", "*/*").build() to client.withReadTimeout(300)
        }
        request.second.newCall(request.first).await().use { response ->
            if (!response.isSuccessful) {
                throw ApiException.from(response.code, Http.errorMessage(withContext(Dispatchers.IO) { response.body.string() }))
            }
            withContext(Dispatchers.IO) {
                val partial = java.io.File(target.parentFile, target.name + ".part")
                partial.outputStream().use { out -> response.body.byteStream().use { it.copyTo(out) } }
                if (!partial.renameTo(target)) throw ApiException.network()
            }
        }
    }

    // Bot profile: upcoming scheduled tasks and the files a Bot made

    suspend fun upcoming(botId: String): List<BotActivity.UpcomingJob> =
        BotActivity.upcoming(json("GET", "/api/octop-bot/bots/" + segment(botId) + "/upcoming"))

    suspend fun library(botId: String): List<BotActivity.LibraryFile> =
        BotActivity.library(json("GET", "/api/octop-bot/bots/" + segment(botId) + "/library"))

    suspend fun setCronEnabled(botId: String, jobId: String, enabled: Boolean) {
        json("PATCH", "/api/agents/" + segment(botId) + "/cron/" + segment(jobId), body = Http.body(buildJsonObject {
            put("enabled", enabled)
        }))
    }

    /** A file's bytes: from a signed object-store link on Octop Bot cloud, otherwise with this session. */
    suspend fun fileBytes(uri: String): ByteArray {
        if (!isCloud) {
            val parsed = (session.baseUrl + uri).toHttpUrl()
            val query = (0 until parsed.querySize).associate { parsed.queryParameterName(it) to parsed.queryParameterValue(it).orEmpty() }
            return raw("GET", parsed.encodedPath, query, http = slowClient)
        }
        val request = Http.request(downloadLink(uri)).build()
        // The signed link carries its own authorization; never send this server's token to the store.
        return Http.client.withReadTimeout(900).newCall(request).await().use { response ->
            if (!response.isSuccessful) throw ApiException.from(response.code, null)
            withContext(Dispatchers.IO) { response.body.bytes() }
        }
    }

    private fun segment(value: String): String = URLEncoder.encode(value, "UTF-8").replace("+", "%20")

    private fun agent(bot: BotProfile) = "/api/agents/" + segment(bot.id)

    private fun group(id: String) = "/api/octop-bot/groups/" + segment(id)

    // Directory

    override suspend fun bots(): List<BotProfile> {
        val workspace = json("GET", "/api/octop-bot/workspace")
        val (bots, _) = ServerProtocol.workspace(workspace)
        directory = bots
        layout = ServerProtocol.layout(workspace)
        return bots
    }

    /** The sections and pins from the last [bots], shared with the web sidebar. */
    @Volatile var layout = DirectoryLayout()
        private set

    /** Saves sections and pins; returns the new revision (HTTP 409 when another device changed them first). */
    suspend fun saveLayout(layout: DirectoryLayout): Long =
        json("PUT", "/api/octop-bot/layout", body = Http.body(ServerProtocol.layoutBody(layout)))
            .asObject()?.long("revision") ?: layout.revision

    suspend fun startBot(bot: BotProfile) { raw("POST", agent(bot) + "/start") }

    override suspend fun setLook(bot: BotProfile, look: Look) {
        json("PUT", "/api/octop-bot/bots/${segment(bot.id)}/appearance", body = Http.body(buildJsonObject {
            put("shape", look.shape)
            put("color", look.color)
        }))
    }

    /** A new teammate Bot with a role prompt and look, like the dashboard's quick create. Returns its id. */
    suspend fun createBot(name: String, role: String, look: Look): String {
        val created = json("POST", "/api/agents", body = Http.body(buildJsonObject {
            put("name", name)
            put("description", role)
            put("system_prompt", role)
        }), http = slowClient)
        val id = created.asObject()?.str("agent_id") ?: throw ApiException.badResponse()
        runCatching { setLook(BotProfile(id, name, look = look), look) }
        return id
    }

    /** Model choice is per Bot on a server (its `default_model`); the phone does not override it. */
    override suspend fun models(): List<ModelOption> = emptyList()

    /** Localized tool names, fetched once per app language; failures fall back to raw names. */
    private suspend fun toolLabels(): Map<String, String> = labelCache ?: runCatching {
        ServerProtocol.toolLabels(json("GET", "/api/i18n/tools"))
    }.onSuccess { labelCache = it }.getOrDefault(emptyMap())

    /** The app language changed: fetch tool labels again on next use. */
    fun forgetToolLabels() {
        labelCache = null
    }

    // Threads

    override suspend fun conversations(bot: BotProfile): List<ConversationSummary> {
        val rows = mutableListOf<JsonElement>()
        val seen = mutableSetOf<String>()
        var offset = 0
        var window: Int? = null
        while (true) {
            val limit = window ?: 50
            val query = mapOf("limit" to limit.toString(), "offset" to (if (window == null) offset else 0).toString())
            val page = json("GET", agent(bot) + "/threads", query).asArray() ?: break
            val added = page.filter { it.asObject()?.str("thread_id")?.let(seen::add) == true }
            rows += added
            if (page.size < limit) break
            if (window != null) {
                if (added.isEmpty()) break
                window = limit * 2
            } else if (added.isEmpty()) {
                // Older servers ignore offset but support requesting a larger window.
                window = offset + 50
            } else offset += page.size
        }
        return ServerProtocol.conversations(JsonArray(rows), bot.id)
    }

    data class Position(val offset: Int = 0, val cursor: String? = null)
    data class Page(val rows: JsonArray, val next: Position?, val pending: HitlRequest?)

    suspend fun historyPage(thread: String, bot: BotProfile, position: Position = Position()): Page {
        val limit = 50
        val query = mapOf("limit" to limit.toString()) + (position.cursor?.let { "cursor" to it } ?: ("offset" to position.offset.toString()))
        repeat(20) {
            val body = json("GET", agent(bot) + "/threads/${segment(thread)}/history", query).asObject() ?: throw ApiException.badResponse()
            if (body.bool("history_loading") != true) {
                val next = if (body.bool("has_more") == true) Position(position.offset + (body.long("limit")?.toInt() ?: limit), body.str("next_cursor")) else null
                return Page(body.arr("messages") ?: JsonArray(emptyList()), next, ServerProtocol.hitlRequest(body["hitl_pending"], toolLabels()))
            }
            delay((body.long("history_retry_after_ms") ?: 800).coerceIn(300, 3000))
        }
        throw ApiException.network()
    }

    suspend fun historyMessages(rows: JsonArray, bot: BotProfile) = ServerProtocol.history(rows, toolLabels(), bot.id)

    override suspend fun messages(conversation: ConversationSummary, bot: BotProfile): List<ChatMessage> =
        transcript(conversation, bot).messages

    override suspend fun transcript(conversation: ConversationSummary, bot: BotProfile): Transcript {
        val page = historyPage(conversation.id, bot)
        return Transcript(historyMessages(page.rows, bot), page.pending)
    }

    override suspend fun deleteConversation(conversation: ConversationSummary, bot: BotProfile) {
        raw("DELETE", agent(bot) + "/threads/${segment(conversation.id)}")
    }

    // Chat over WebSocket

    override fun send(
        text: String,
        messageId: String,
        images: List<ImageAttachment>,
        bot: BotProfile,
        conversation: String?,
        history: List<ChatMessage>,
        model: String?,
        device: DeviceToolbox,
    ): Flow<StreamEvent> = channelFlow {
        val threadId = conversation ?: run {
            val created = json("POST", agent(bot) + "/threads").asObject()?.str("thread_id") ?: throw ApiException.badResponse()
            send(StreamEvent.Conversation(created))
            created
        }
        val deviceTools = device.offered().map { it.name }
        val content = if (images.isEmpty()) JsonPrimitive(text) else {
            ServerProtocol.imageContent(text, images.mapIndexed { index, image -> upload(image, index, bot) })
        }
        val frames = Channel<String>(Channel.UNLIMITED)
        val socket = threadSocket(bot, frames)
        sockets[threadId] = socket
        val pinger = launch {
            while (true) {
                delay(25_000)
                socket.send(ServerProtocol.ping.toString())
            }
        }
        try {
            socket.send(ServerProtocol.userTurn(threadId, text, content, model, deviceTools, messageId).toString())
            val mapper = ServerProtocol.FrameMapper(toolLabels())
            for (raw in frames) {
                val frame = Http.parse(raw).asObject() ?: continue
                when (val outcome = mapper.map(frame, threadId)) {
                    is ServerProtocol.FrameMapper.Outcome.Events -> outcome.events.forEach { send(it) }
                    ServerProtocol.FrameMapper.Outcome.Finished -> return@channelFlow
                }
            }
        } finally {
            pinger.cancel()
            sockets.remove(threadId)
            socket.close(1000, null)
        }
    }

    private fun threadSocket(bot: BotProfile, frames: Channel<String>): WebSocket {
        val wsUrl = url(agent(bot) + "/chat/ws", mapOf("token" to session.token))
            .replaceFirst("https://", "wss://").replaceFirst("http://", "ws://")
        return Http.client.newWebSocket(
            Http.request(wsUrl).build(),
            object : WebSocketListener() {
                override fun onMessage(webSocket: WebSocket, text: String) {
                    frames.trySend(text)
                }

                override fun onClosing(webSocket: WebSocket, code: Int, reason: String) {
                    frames.close(ServerProtocol.closeError(code, reason))
                }

                override fun onFailure(webSocket: WebSocket, t: Throwable, response: Response?) {
                    frames.close(ServerProtocol.handshakeError(response?.code))
                }
            },
        )
    }

    sealed interface Observation {
        data class Status(val active: Boolean, val turn: String?) : Observation
        data class User(val row: ChatMessage) : Observation
        data object Finished : Observation
        data class Delta(val event: StreamEvent) : Observation
    }

    fun observe(thread: String, bot: BotProfile): Flow<Observation> = channelFlow {
        val frames = Channel<String>(Channel.UNLIMITED)
        val socket = threadSocket(bot, frames)
        try {
            socket.send(buildJsonObject { put("type", "subscribe"); put("thread_id", thread) }.toString())
            var mapper = ServerProtocol.FrameMapper(toolLabels())
            for (raw in frames) {
                val frame = Http.parse(raw).asObject() ?: continue
                if (frame.str("thread_id") != thread) continue
                when (frame.str("type")) {
                    "turn.started", "turn.resumed" -> send(Observation.Status(true, frame.str("turn_id")))
                    "turn_status" -> send(Observation.Status(frame.bool("active") == true, frame.str("turn_id")))
                    "user" -> send(Observation.User(ChatMessage(id = frame.str("message_id") ?: java.util.UUID.randomUUID().toString(),
                        role = io.github.alisonxx.octopbot.model.MessageRole.User, text = frame.str("content").orEmpty())))
                    "turn.ended" -> {
                        send(Observation.Finished)
                        mapper = ServerProtocol.FrameMapper(toolLabels())
                    }
                    else -> (mapper.map(frame, thread) as? ServerProtocol.FrameMapper.Outcome.Events)?.events?.forEach {
                        send(Observation.Delta(it))
                    }
                }
            }
        } finally {
            socket.cancel()
        }
    }

    private suspend fun upload(image: ImageAttachment, index: Int, bot: BotProfile): JsonObject {
        val name = "photo-${System.currentTimeMillis() / 1000}-${index + 1}.jpg"
        val form = Http.form(listOf(FormPart.File("file", image.jpeg, name, "image/jpeg")))
        return json("POST", agent(bot) + "/upload", body = form, http = slowClient).asObject() ?: throw ApiException.badResponse()
    }

    /** `POST chat/hitl/resume`; its SSE `chunk` frames have the socket's shapes and end with `done`. */
    override fun resumeHitl(
        bot: BotProfile,
        conversation: String,
        pendingId: String?,
        decisions: List<HitlDecision>,
    ): Flow<StreamEvent> = channelFlow {
        val request = Http.request(url(agent(bot) + "/chat/hitl/resume"))
            .header("Accept", "text/event-stream")
            .post(Http.body(ServerProtocol.hitlResume(conversation, pendingId, decisions)))
            .build()
        val call = slowClient.newCall(request)
        val mapper = ServerProtocol.FrameMapper(toolLabels(), endsOnDone = true)
        try {
            // Reading and closing both stay off the main thread: closing a body that still has bytes drains it.
            withContext(Dispatchers.IO) {
                call.await().use { response ->
                    if (!response.isSuccessful) throw ApiException.fromBody(response.code, response.body.string())
                    var complete = false
                    response.body.source().forEachSseEvent { event ->
                        val frame = Http.parse(event.data).asObject() ?: return@forEachSseEvent true
                        when (val outcome = mapper.map(frame, conversation)) {
                            is ServerProtocol.FrameMapper.Outcome.Events -> {
                                outcome.events.forEach { send(it) }
                                true
                            }
                            ServerProtocol.FrameMapper.Outcome.Finished -> {
                                complete = true
                                false
                            }
                        }
                    }
                    if (!complete) throw ApiException.network()
                    // `done` ends the reply; whatever follows is dropped, not drained.
                    call.cancel()
                }
            }
        } finally {
            call.cancel()
        }
    }

    override suspend fun stop(conversation: String, bot: BotProfile) {
        sockets[conversation]?.send(ServerProtocol.cancel(conversation).toString())
    }

    // Groups

    suspend fun groups(): List<GroupSummary> {
        if (directory.isEmpty()) bots()
        return ServerProtocol.groups(json("GET", "/api/octop-bot/groups"))
    }

    /** [people]: Lynxce friends to add (a group with friends, cloud only); [adminId] null = no admin. */
    suspend fun createGroup(
        name: String,
        members: List<BotProfile>,
        people: List<String> = emptyList(),
        adminId: String? = ServerProtocol.defaultAdmin(members),
        replyMode: String = "admin_first",
    ) {
        json("POST", "/api/octop-bot/groups", body = Http.body(ServerProtocol.groupCreate(name, members, people, adminId, replyMode)))
    }

    suspend fun groupMembers(groupId: String): GroupMembers = ServerProtocol.groupMembers(json("GET", group(groupId) + "/members"))

    /** Adds my friends; returns the ids still pending (they haven't opened Octop Bot and got a Lynxce invitation). */
    suspend fun addGroupPeople(groupId: String, lynxceIds: List<String>): List<String> {
        val body = buildJsonObject { putJsonArray("lynxce_ids") { lynxceIds.forEach { add(JsonPrimitive(it)) } } }
        return json("POST", group(groupId) + "/people", body = Http.body(body)).asObject()?.arr("pending")
            ?.mapNotNull { it.asString() }.orEmpty()
    }

    suspend fun removeGroupPerson(groupId: String, lynxceId: String) {
        raw("DELETE", group(groupId) + "/people/" + segment(lynxceId))
    }

    suspend fun leaveGroup(groupId: String) { raw("POST", group(groupId) + "/leave") }

    suspend fun addGroupBots(groupId: String, agentIds: List<String>) {
        val body = buildJsonObject { putJsonArray("agent_ids") { agentIds.forEach { add(JsonPrimitive(it)) } } }
        json("POST", group(groupId) + "/bots", body = Http.body(body))
    }

    suspend fun removeGroupBot(groupId: String, agentId: String) {
        raw("DELETE", group(groupId) + "/bots/" + segment(agentId))
    }

    suspend fun setGroupMemberInvite(groupId: String, allowed: Boolean) {
        json("PATCH", group(groupId), body = Http.body(buildJsonObject { put("allow_member_invite", allowed) }))
    }

    /** [reason] is one of [FriendsProtocol.REPORT_REASONS]. */
    suspend fun reportGroupMessage(groupId: String, messageId: String, reason: String) {
        raw("POST", group(groupId) + "/messages/" + segment(messageId) + "/report", body = Http.body(buildJsonObject { put("reason", reason) }))
    }

    /** Moves my read cursor to the latest message (clears the directory's unread and @me). */
    suspend fun markGroupRead(groupId: String) { raw("POST", group(groupId) + "/read") }

    suspend fun groupActivity(): List<GroupActivity> = ServerProtocol.groupActivity(json("GET", "/api/octop-bot/activity"))

    /** Whether people in my groups may @ my Bot. */
    suspend fun botGuests(agentId: String): Boolean =
        json("GET", "/api/octop-bot/groups/bots/" + segment(agentId) + "/guests").asObject()?.bool("accepts_guests") ?: true

    suspend fun setBotGuests(agentId: String, open: Boolean): Boolean =
        json("PUT", "/api/octop-bot/groups/bots/" + segment(agentId) + "/guests", body = Http.body(buildJsonObject { put("accepts_guests", open) }))
            .asObject()?.bool("accepts_guests") ?: open

    suspend fun groupMessages(groupId: String, afterId: String?): List<GroupMessage> =
        ServerProtocol.groupMessages(json("GET", group(groupId) + "/messages", afterId?.let { mapOf("after_id" to it) }.orEmpty()))

    suspend fun groupDrafts(groupId: String): List<GroupDraft> = ServerProtocol.groupDrafts(json("GET", group(groupId) + "/drafts"))

    /** Blocks until every addressed Bot finished; idempotent per [requestId]. */
    suspend fun postGroupMessage(groupId: String, requestId: String, text: String, mentionIds: List<String>, mentionPeople: List<String> = emptyList()) {
        raw(
            "POST",
            group(groupId) + "/messages",
            body = Http.body(ServerProtocol.groupPost(requestId, text, mentionIds, mentionPeople)),
            http = slowClient,
        )
    }

    suspend fun groupMemory(groupId: String): String = json("GET", group(groupId) + "/memory").asObject()?.str("text").orEmpty()

    suspend fun groupGoal(groupId: String): GroupGoal? = ServerProtocol.groupGoal(json("GET", group(groupId) + "/goal"))

    // Voice calls (mobile/PROTOCOL.md §V)

    /** Where the call endpoints live: this server, or a debug build's stand-in ([debugCallBase]). */
    private val callBase: String get() = debugCallBase?.takeIf { BuildConfig.DEBUG } ?: session.baseUrl

    private fun callAgent(botId: String) = "/api/agents/" + segment(botId) + "/voice-call"

    suspend fun callSettings(botId: String): CallProtocol.Settings =
        CallProtocol.settings(json("GET", callAgent(botId), base = callBase)) ?: throw ApiException.badResponse()

    /** [voice] null follows the account default. */
    suspend fun setCallVoice(botId: String, voice: String?): CallProtocol.Settings =
        CallProtocol.settings(json("PUT", callAgent(botId), body = Http.body(CallProtocol.voiceBody(voice)), base = callBase))
            ?: throw ApiException.badResponse()

    suspend fun callVoices(): CallProtocol.Voices =
        CallProtocol.voices(json("GET", "/api/voice-call/voices", base = callBase)) ?: throw ApiException.badResponse()

    suspend fun setDefaultCallVoice(voice: String) {
        raw("PUT", "/api/voice-call/default", body = Http.body(CallProtocol.voiceBody(voice)), base = callBase)
    }

    /** About five seconds of the voice (AAC in MP4). */
    suspend fun callVoicePreview(voice: String): ByteArray =
        raw("GET", "/api/voice-call/voices/" + segment(voice) + "/preview", base = callBase)

    /** A voice's `avatar` path from [callVoices] as a full URL (public, no auth). */
    fun callAssetUrl(path: String): String = if (path.startsWith("http://") || path.startsWith("https://")) path else callBase.trimEnd('/') + path

    suspend fun callPreferences(): CallProtocol.Preferences =
        CallProtocol.preferences(json("GET", "/api/voice-call/preferences", base = callBase)) ?: throw ApiException.badResponse()

    suspend fun setCallGreeting(greeting: Boolean): CallProtocol.Preferences =
        CallProtocol.preferences(json("PUT", "/api/voice-call/preferences", body = Http.body(CallProtocol.greetingBody(greeting)), base = callBase))
            ?: throw ApiException.badResponse()

    /** Saves the user's own 千问 key on the server (never kept on the phone). */
    suspend fun saveCallKey(apiKey: String): CallProtocol.Preferences =
        CallProtocol.preferences(json("PUT", "/api/voice-call/own-key", body = Http.body(CallProtocol.ownKeyBody(apiKey)), base = callBase))
            ?: throw ApiException.badResponse()

    suspend fun removeCallKey(): CallProtocol.Preferences =
        CallProtocol.preferences(json("DELETE", "/api/voice-call/own-key", base = callBase)) ?: throw ApiException.badResponse()

    /** [apiKey] null tests the saved key. */
    suspend fun testCallKey(apiKey: String?): CallProtocol.KeyTest =
        CallProtocol.keyTest(json("POST", "/api/voice-call/own-key/test", body = Http.body(CallProtocol.keyTestBody(apiKey)), base = callBase))
            ?: throw ApiException.badResponse()

    /** The call socket; [callId] and [resume] rejoin a dropped call. */
    fun callSocketUrl(botId: String, threadId: String?, voice: String?, callId: String?, resume: String?): String =
        url(callAgent(botId) + "/ws", CallProtocol.socketQuery(session.token, threadId, voice, callId, resume), callBase)
            .replaceFirst("https://", "wss://").replaceFirst("http://", "ws://")

    // Voice and account

    override suspend fun voiceSupport(): VoiceSupport = voice ?: runCatching {
        ServerProtocol.voiceSupport(json("GET", "/api/voice/active"))
    }.getOrDefault(VoiceSupport(stt = false, tts = false)).also { voice = it }

    override suspend fun transcribe(audio: ByteArray): String {
        val form = Http.form(
            listOf(
                FormPart.File("audio", audio, "voice.m4a", "audio/mp4"),
                FormPart.Field("language", if (Http.isChinese()) "zh-CN" else "en-US"),
            ),
        )
        return json("POST", "/api/voice/stt", body = form, http = slowClient).asObject()?.str("text").orEmpty()
    }

    override suspend fun speech(text: String): ByteArray =
        raw("POST", "/api/voice/tts", body = Http.body(buildJsonObject { put("text", text.take(4000)) }), http = slowClient)

    override suspend fun registerPush(token: String): Boolean {
        val body = buildJsonObject {
            put("platform", "android")
            put("token", token)
            put("bundle_id", BuildConfig.APPLICATION_ID)
            put("app_version", BuildConfig.VERSION_NAME)
            put("device_name", Build.MODEL.take(120))
        }
        return call("POST", ServerNotifications.DEVICES_PATH, body).asObject()?.get("push")?.jsonPrimitive?.booleanOrNull == true
    }

    override suspend fun unregisterPush(token: String) {
        runCatching { raw("DELETE", ServerNotifications.DEVICES_PATH + "/" + token) }
    }

    override suspend fun signOut() {
        sockets.values.forEach { it.cancel() }
        background.cancel()
        store.setServerSession(null)
    }
}
