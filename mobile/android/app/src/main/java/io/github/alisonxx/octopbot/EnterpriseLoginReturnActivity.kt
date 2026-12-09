package io.github.alisonxx.octopbot

import android.app.Activity
import android.content.Intent
import android.os.Bundle

/**
 * Receives `octop-bot://enterprise-login#…` from the browser and hands it to [MainActivity], clearing the
 * Custom Tab that sat above it. Opening MainActivity straight from the link would stack a second copy.
 */
class EnterpriseLoginReturnActivity : Activity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        startActivity(
            Intent(this, MainActivity::class.java)
                .setAction(Intent.ACTION_VIEW)
                .setData(intent.data)
                .addFlags(Intent.FLAG_ACTIVITY_CLEAR_TOP or Intent.FLAG_ACTIVITY_SINGLE_TOP),
        )
        finish()
    }
}
