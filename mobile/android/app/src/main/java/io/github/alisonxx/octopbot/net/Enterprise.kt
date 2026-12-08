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

/** What Settings knows about enterprise plans on this server. */
sealed interface EnterpriseOffer {
    /** Not offered here (self-hosted, phone-only, or the cloud's flag is off). */
    data object Off : EnterpriseOffer

    /** Offered; [discovery] is null when the account's standing could not be read (the plain invitation shows). */
    data class Standing(val discovery: EnterpriseDiscovery?) : EnterpriseOffer {
        /** The account has an active plan: no invitation, status only. */
        val active: Boolean get() = discovery?.offer == false
    }
}

/** `server-info.capabilities.enterprise_offer`, then the account's standing. */
suspend fun ServerBackend.enterpriseOffer(): EnterpriseOffer {
    if (!isCloud) return EnterpriseOffer.Off
    val info = runCatching { call("GET", "/api/octop-bot/server-info") }.getOrNull().asObject()
    if (info?.obj("capabilities")?.bool("enterprise_offer") != true) return EnterpriseOffer.Off
    return EnterpriseOffer.Standing(runCatching { EnterpriseDiscovery.parse(call("GET", "/api/octop-bot/enterprise/discover")) }.getOrNull())
}
