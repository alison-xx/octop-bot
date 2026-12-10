package io.github.alisonxx.octopbot.net

import io.github.alisonxx.octopbot.R
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class EnterpriseTest {
    @Test
    fun parsesDiscovery() {
        val lapsed = EnterpriseDiscovery.parse(
            Http.parse(
                """{"offer":true,"is_enterprise":true,"active":false,"can_manage":false,
                   "organization_name":"Acme","plan_name":null,"pricing_url":"https://octop-bot.lynxce.cn/pricing.html#enterprise"}""",
            ),
        )!!
        assertTrue(lapsed.offer && lapsed.isEnterprise)
        assertFalse(lapsed.canManage)
        assertEquals("Acme", lapsed.organizationName)
        assertNull(lapsed.planName)
        assertFalse(EnterpriseOffer.Standing(lapsed).active)
        val active = EnterpriseDiscovery.parse(Http.parse("""{"offer":false,"is_enterprise":true,"active":true}"""))
        assertTrue(EnterpriseOffer.Standing(active).active)
        assertFalse(EnterpriseOffer.Standing(null).active)
        assertNull(EnterpriseDiscovery.parse(Http.parse("[]")))
    }

    @Test
    fun parsesMemberQuota() {
        val quota = EnterpriseQuota.parse(Http.parse("""{"limited":true,"monthly_credits":100,"used_credits":37.5,"remaining_credits":62.5}"""))
        assertEquals(EnterpriseQuota(100.0, 37.5), quota)
        // Sharing the company credits, or no limit to show, is no quota line at all.
        assertNull(EnterpriseQuota.parse(Http.parse("""{"limited":false}""")))
        assertNull(EnterpriseQuota.parse(Http.parse("""{"limited":true,"monthly_credits":null}""")))
        assertNull(EnterpriseQuota.parse(null))
    }

    @Test
    fun browserSignIn() {
        fun signIn(text: String) = Http.parse(text).asObject()?.get("sign_in")
        assertTrue(EnterpriseLogin.isBrowserSignIn(signIn("""{"sign_in":["lynxce_browser"]}""")))
        assertFalse(EnterpriseLogin.isBrowserSignIn(signIn("""{"sign_in":["lynxce"]}""")))
        assertFalse(EnterpriseLogin.isBrowserSignIn(signIn("""{}""")))
        // A private deployment (enterprise license) signs in with the server's own accounts.
        assertTrue(EnterpriseLogin.isPasswordSignIn(signIn("""{"sign_in":["password"]}""")))
        assertFalse(EnterpriseLogin.isPasswordSignIn(signIn("""{"sign_in":["lynxce","password"]}""")))
        assertFalse(EnterpriseLogin.isPasswordSignIn(signIn("""{}""")))
        assertEquals("https://acme.bot.lynxce.cn/api/enterprise/login?client=app", EnterpriseLogin.startUrl("https://acme.bot.lynxce.cn"))
        assertEquals(EnterpriseLogin.Outcome.Code("a-b_c"), EnterpriseLogin.outcome("octop-bot://enterprise-login#code=a-b_c"))
        assertEquals(EnterpriseLogin.Outcome.Failed("not_member"), EnterpriseLogin.outcome("octop-bot://enterprise-login#error=not_member"))
        assertEquals(EnterpriseLogin.Outcome.Failed("generic"), EnterpriseLogin.outcome("octop-bot://enterprise-login"))
        assertNull(EnterpriseLogin.outcome("octop-bot://recharge/done"))
        assertFalse(EnterpriseLogin.isReturn("octop-bot://recharge/done"))
        // Lynxce sends access_denied both when the person cancels and when the company refuses them.
        assertEquals(R.string.enterprise_login_error_denied, EnterpriseLogin.message("denied"))
    }

    @Test
    fun parsesCompanyInstance() {
        val sleeping = EnterpriseDiscovery.parse(
            Http.parse("""{"offer":false,"instance_url":"https://acme.bot.lynxce.cn","instance_status":"sleeping"}"""),
        )!!
        assertEquals("https://acme.bot.lynxce.cn", sleeping.instance?.url)
        assertEquals(EnterpriseInstance.Status.Sleeping, sleeping.instance?.status)
        assertTrue(sleeping.instance!!.canEnter)
        assertFalse(EnterpriseInstance.parse("https://acme.bot.lynxce.cn", "suspended")!!.canEnter)
        // Plain http, an unknown status or a missing half is no way in at all.
        assertNull(EnterpriseInstance.parse("http://acme.bot.lynxce.cn", "active"))
        assertNull(EnterpriseInstance.parse("https://acme.bot.lynxce.cn", "ready"))
        assertNull(EnterpriseInstance.parse(null, null))
        assertNull(EnterpriseDiscovery.parse(Http.parse("""{"offer":true}"""))!!.instance)
    }

    @Test
    fun plansUrlMarksTheApp() {
        assertEquals(
            "https://octop-bot.lynxce.cn/pricing.html?from=android#enterprise",
            EnterpriseDiscovery.plansUrl("https://octop-bot.lynxce.cn/pricing.html?from=web#enterprise"),
        )
        assertEquals("https://octop-bot.lynxce.cn/pricing.html?from=android#enterprise", EnterpriseDiscovery.plansUrl(null))
        assertNull(EnterpriseDiscovery.plansUrl("http://example.com/pricing"))
    }
}
