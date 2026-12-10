package io.github.alisonxx.octopbot.net

import io.github.alisonxx.octopbot.R
import kotlinx.coroutines.flow.MutableStateFlow
import java.net.URLDecoder
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonPrimitive

/**
 * Signing in to a company's enterprise space in the browser (`server-info.sign_in == ["lynxce_browser"]`):
 * the member authorizes on Lynxce in a Custom Tab, the server sends the browser back to
 * `octop-bot://enterprise-login` with a one-time code, and the app exchanges that code for a session.
 */
object EnterpriseLogin {
    /** The old code sign-in on such a server answers 403 with this code. */
    const val BROWSER_REQUIRED = "ENTERPRISE_BROWSER_SIGN_IN"
    const val RETURN = "octop-bot://enterprise-login"

    sealed interface Outcome {
        data class Code(val code: String) : Outcome
        /** `state`, `denied`, `invalid_token`, `exchange`, `not_member`, `disabled` or `generic`. */
        data class Failed(val reason: String) : Outcome
    }

    /** The return the browser delivered, until the sign-in screen takes it. */
    val returns = MutableStateFlow<String?>(null)

    fun isBrowserSignIn(signIn: JsonElement?): Boolean =
        (signIn as? JsonArray)?.map { (it as? JsonPrimitive)?.content } == listOf("lynxce_browser")

    /** A private deployment signs in only with the server's own accounts (`sign_in == ["password"]`). */
    fun isPasswordSignIn(signIn: JsonElement?): Boolean =
        (signIn as? JsonArray)?.map { (it as? JsonPrimitive)?.content } == listOf("password")

    fun startUrl(base: String): String = "$base/api/enterprise/login?client=app"

    fun isReturn(url: String?): Boolean = url != null && outcome(url) != null

    /** `octop-bot://enterprise-login#code=…` or `#error=…`; null for any other URL. */
    fun outcome(url: String): Outcome? {
        val (target, fragment) = url.split('#', limit = 2).let { it[0] to it.getOrElse(1) { "" } }
        if (target.trimEnd('/') != RETURN) return null
        val params = fragment.split('&').mapNotNull { pair ->
            val parts = pair.split('=', limit = 2)
            if (parts.size == 2) parts[0] to URLDecoder.decode(parts[1], "UTF-8") else null
        }.toMap()
        params["code"]?.takeIf { it.isNotEmpty() }?.let { return Outcome.Code(it) }
        return Outcome.Failed(params["error"] ?: "generic")
    }

    fun message(reason: String): Int = when (reason) {
        "state" -> R.string.enterprise_login_error_state
        "denied" -> R.string.enterprise_login_error_denied
        "not_member" -> R.string.enterprise_login_error_not_member
        "disabled" -> R.string.enterprise_login_error_disabled
        else -> R.string.enterprise_login_error_generic
    }
}
