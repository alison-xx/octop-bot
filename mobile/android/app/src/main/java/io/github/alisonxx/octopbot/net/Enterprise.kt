package io.github.alisonxx.octopbot.net

import kotlinx.serialization.json.JsonElement
import okhttp3.HttpUrl.Companion.toHttpUrlOrNull

/** The signed-in Lynxce account's enterprise standing (Octop Bot cloud, `GET /api/octop-bot/enterprise/discover`). */
data class EnterpriseDiscovery(
    /** Invite the account to open an enterprise plan. */
    val offer: Boolean,
    val isEnterprise: Boolean,
    val active: Boolean,
    val canManage: Boolean,
    val organizationName: String?,
    val planName: String?,
    val pricingUrl: String?,
    /** The company's own space (its dedicated instance), once it has one. */
    val instance: EnterpriseInstance? = null,
) {
    companion object {
        const val FALLBACK_PRICING = "https://octop-bot.lynxce.cn/pricing.html#enterprise"

        fun parse(json: JsonElement?): EnterpriseDiscovery? {
            val obj = json.asObject() ?: return null
            return EnterpriseDiscovery(
                offer = obj.bool("offer") ?: true,
                isEnterprise = obj.bool("is_enterprise") ?: false,
                active = obj.bool("active") ?: false,
                canManage = obj.bool("can_manage") ?: false,
                organizationName = obj.str("organization_name"),
                planName = obj.str("plan_name"),
                pricingUrl = obj.str("pricing_url"),
                instance = EnterpriseInstance.parse(obj.str("instance_url"), obj.str("instance_status")),
            )
        }

        /** The enterprise plans on the website, marked as opened from this app; null for anything but https. */
        fun plansUrl(pricing: String?, from: String = "android"): String? {
            val url = (pricing?.takeIf { it.isNotBlank() } ?: FALLBACK_PRICING).toHttpUrlOrNull() ?: return null
            if (!url.isHttps) return null
            return url.newBuilder().setQueryParameter("from", from).build().toString()
        }
    }
}

/** `discover`'s `instance_url` (https only) and `instance_status`. */
data class EnterpriseInstance(val url: String, val status: Status) {
    enum class Status(val wire: String) {
        /** Open: sign in now. */
        Active("active"),
        /** Asleep: the first visit wakes it in about a minute. */
        Sleeping("sleeping"),
        /** Paused by the company. */
        Suspended("suspended"),
        /** Not open to members yet. */
        Preparing("preparing"),
    }

    val canEnter: Boolean get() = status == Status.Active || status == Status.Sleeping

    companion object {
        fun parse(url: String?, status: String?): EnterpriseInstance? {
            val parsed = url?.toHttpUrlOrNull()?.takeIf { it.isHttps } ?: return null
            val known = Status.entries.firstOrNull { it.wire == status } ?: return null
            return EnterpriseInstance(parsed.toString().trimEnd('/'), known)
        }
    }
}

/** A member's monthly company quota on a hosted company instance (`/api/enterprise/me/quota`). */
data class EnterpriseQuota(val monthly: Double, val used: Double) {
    companion object {
        /** null when the member shares the company credits (`limited: false`) or the body is unusable. */
        fun parse(json: JsonElement?): EnterpriseQuota? {
            val body = json.asObject() ?: return null
            if (body.bool("limited") != true) return null
            val monthly = body.double("monthly_credits") ?: return null
            return EnterpriseQuota(monthly, body.double("used_credits") ?: 0.0)
        }
    }
}

/** What Settings knows about enterprise plans on this server. */
sealed interface EnterpriseOffer {
    /** Not offered here (self-hosted, phone-only, or the cloud's flag is off). */
    data object Off : EnterpriseOffer

    /**
     * Signed in to a company's own space (`server-info.enterprise`): its name, possibly empty, and the
     * member's monthly [quota] when Lynxce enforces one.
     */
    data class Space(val organization: String, val quota: EnterpriseQuota? = null) : EnterpriseOffer

    /** Offered; [discovery] is null when the account's standing could not be read (the plain invitation shows). */
    data class Standing(val discovery: EnterpriseDiscovery?) : EnterpriseOffer {
        /** The account has an active plan: no invitation, status only. */
        val active: Boolean get() = discovery?.offer == false
    }
}

/**
 * A company's own space (`server-info.enterprise`, named by `/api/enterprise/me`); otherwise
 * `server-info.capabilities.enterprise_offer`, then the account's standing.
 */
suspend fun ServerBackend.enterpriseOffer(): EnterpriseOffer {
    val info = runCatching { call("GET", "/api/octop-bot/server-info") }.getOrNull().asObject() ?: return EnterpriseOffer.Off
    if (info.bool("enterprise") == true) {
        val me = runCatching { call("GET", "/api/enterprise/me") }.getOrNull().asObject()
        val name = me?.str("organization_name")?.trim().orEmpty()
        // A private deployment has no Lynxce, so no member quota (web: the account menu's `company`).
        if (info.obj("capabilities")?.bool("enterprise_license") == true) return EnterpriseOffer.Space(name)
        return EnterpriseOffer.Space(name, EnterpriseQuota.parse(runCatching { call("GET", "/api/enterprise/me/quota") }.getOrNull()))
    }
    if (!isCloud || info.obj("capabilities")?.bool("enterprise_offer") != true) return EnterpriseOffer.Off
    return EnterpriseOffer.Standing(runCatching { EnterpriseDiscovery.parse(call("GET", "/api/octop-bot/enterprise/discover")) }.getOrNull())
}

/** Whether this server is a company's own space (`server-info.enterprise`); null when unreadable. */
suspend fun ServerBackend.isEnterpriseSpace(): Boolean? =
    runCatching { call("GET", "/api/octop-bot/server-info") }.getOrNull().asObject()?.let { it.bool("enterprise") == true }

/**
 * The company watermark's「姓名 · 账号」when the company turned it on (`/api/enterprise/me`), null
 * when off. Throws when it could not be read: the caller keeps what it shows.
 */
suspend fun ServerBackend.enterpriseWatermark(): String? {
    val me = call("GET", "/api/enterprise/me").asObject()
    if (me?.bool("watermark") != true) return null
    return me.str("watermark_label")?.trim()?.takeIf { it.isNotEmpty() }
}
