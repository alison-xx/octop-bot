package io.github.alisonxx.octopbot.net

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
    fun plansUrlMarksTheApp() {
        assertEquals(
            "https://octop-bot.lynxce.cn/pricing.html?from=android#enterprise",
            EnterpriseDiscovery.plansUrl("https://octop-bot.lynxce.cn/pricing.html?from=web#enterprise"),
        )
        assertEquals("https://octop-bot.lynxce.cn/pricing.html?from=android#enterprise", EnterpriseDiscovery.plansUrl(null))
        assertNull(EnterpriseDiscovery.plansUrl("http://example.com/pricing"))
    }
}
