package io.github.alisonxx.octopbot.ui.settings

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.rounded.OpenInNew
import androidx.compose.material.icons.rounded.AccountBalanceWallet
import androidx.compose.material.icons.rounded.AccountTree
import androidx.compose.material.icons.rounded.Business
import androidx.compose.material.icons.rounded.ManageAccounts
import androidx.compose.material.icons.rounded.Verified
import androidx.compose.material.icons.rounded.WarningAmber
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.tooling.preview.Preview
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import io.github.alisonxx.octopbot.R
import io.github.alisonxx.octopbot.app.AppViewModel
import io.github.alisonxx.octopbot.net.EnterpriseDiscovery
import io.github.alisonxx.octopbot.net.EnterpriseOffer
import io.github.alisonxx.octopbot.ui.common.BackButton
import io.github.alisonxx.octopbot.ui.common.TopBar
import io.github.alisonxx.octopbot.ui.common.TopBarTitle
import io.github.alisonxx.octopbot.ui.common.openCheckout
import io.github.alisonxx.octopbot.ui.theme.LocalPalette
import io.github.alisonxx.octopbot.ui.theme.OctopTheme

/** Settings → Enterprise (Octop Bot cloud): the account's enterprise plan, or an invitation to open one. */
@Composable
fun EnterpriseScreen(model: AppViewModel, onBack: () -> Unit) {
    val offer by model.enterprise.collectAsStateWithLifecycle()
    val context = LocalContext.current
    Enterprise(
        discovery = (offer as? EnterpriseOffer.Standing)?.discovery,
        onBack = onBack,
        onPlans = { url -> openCheckout(context, url) },
    )
}

private class Benefit(val icon: ImageVector, val color: Color, val title: Int, val text: Int)

private val benefits = listOf(
    Benefit(Icons.Rounded.Business, Color(0xFF0A84FF), R.string.enterprise_benefit_configure_title, R.string.enterprise_benefit_configure_text),
    Benefit(Icons.Rounded.AccountTree, Color(0xFFAF52DE), R.string.enterprise_benefit_permissions_title, R.string.enterprise_benefit_permissions_text),
    Benefit(Icons.Rounded.AccountBalanceWallet, Color(0xFFFF9500), R.string.enterprise_benefit_billing_title, R.string.enterprise_benefit_billing_text),
    Benefit(Icons.Rounded.ManageAccounts, Color(0xFF30B0C7), R.string.enterprise_benefit_handover_title, R.string.enterprise_benefit_handover_text),
)

@Composable
fun Enterprise(discovery: EnterpriseDiscovery?, onBack: () -> Unit, onPlans: (String) -> Unit) {
    val palette = LocalPalette.current
    val organization = discovery?.organizationName.orEmpty()
    Column(Modifier.fillMaxSize()) {
        TopBar(leading = { BackButton(onBack) }) { TopBarTitle(stringResource(R.string.enterprise_title)) }
        Column(
            Modifier
                .weight(1f)
                .verticalScroll(rememberScrollState())
                .padding(horizontal = 16.dp)
                .navigationBarsPadding(),
        ) {
            if (discovery != null && !discovery.offer) {
                Status(
                    Icons.Rounded.Verified, Color(0xFF34C759),
                    stringResource(R.string.enterprise_active, organization, discovery.planName.orEmpty()),
                    stringResource(R.string.enterprise_active_hint),
                )
                return@Column
            }
            Text(
                stringResource(R.string.enterprise_description),
                style = MaterialTheme.typography.bodyMedium,
                color = palette.secondary,
                modifier = Modifier.padding(start = 4.dp, end = 4.dp, top = 8.dp),
            )
            if (discovery?.isEnterprise == true) {
                Status(
                    Icons.Rounded.WarningAmber, Color(0xFFFF9500),
                    stringResource(R.string.enterprise_inactive, organization),
                    stringResource(if (discovery.canManage) R.string.enterprise_inactive_manager else R.string.enterprise_inactive_member),
                )
            }
            Column(Modifier.padding(top = 16.dp).clip(RoundedCornerShape(18.dp)).background(palette.surface)) {
                benefits.forEachIndexed { index, benefit ->
                    if (index > 0) HorizontalDivider(color = palette.hairline.copy(alpha = 0.6f), modifier = Modifier.padding(start = 60.dp))
                    Row(Modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 12.dp), verticalAlignment = Alignment.CenterVertically) {
                        SettingsIcon(RowIcon(benefit.icon, benefit.color))
                        Column {
                            Text(stringResource(benefit.title), style = MaterialTheme.typography.bodyLarge, fontWeight = FontWeight.SemiBold, color = palette.text)
                            Text(stringResource(benefit.text), style = MaterialTheme.typography.bodySmall, color = palette.secondary)
                        }
                    }
                }
            }
            Spacer(Modifier.height(20.dp))
            Button(
                onClick = { EnterpriseDiscovery.plansUrl(discovery?.pricingUrl)?.let(onPlans) },
                modifier = Modifier.fillMaxWidth().height(48.dp),
                colors = ButtonDefaults.buttonColors(containerColor = palette.text, contentColor = palette.background),
            ) {
                Text(stringResource(R.string.enterprise_view_plans), style = MaterialTheme.typography.titleMedium)
                Spacer(Modifier.width(6.dp))
                Icon(Icons.AutoMirrored.Rounded.OpenInNew, contentDescription = null, modifier = Modifier.size(16.dp))
            }
            Text(
                stringResource(R.string.enterprise_footnote),
                style = MaterialTheme.typography.bodySmall,
                color = palette.secondary,
                modifier = Modifier.fillMaxWidth().padding(top = 10.dp, bottom = 32.dp),
                textAlign = TextAlign.Center,
            )
        }
    }
}

@Composable
private fun Status(icon: ImageVector, color: Color, title: String, hint: String) {
    val palette = LocalPalette.current
    Row(
        Modifier
            .padding(top = 16.dp)
            .fillMaxWidth()
            .clip(RoundedCornerShape(18.dp))
            .background(palette.surface)
            .padding(16.dp),
    ) {
        Icon(icon, contentDescription = null, tint = color, modifier = Modifier.size(24.dp))
        Spacer(Modifier.width(12.dp))
        Column {
            Text(title, style = MaterialTheme.typography.bodyLarge, fontWeight = FontWeight.SemiBold, color = palette.text)
            Spacer(Modifier.height(3.dp))
            Text(hint, style = MaterialTheme.typography.bodySmall, color = palette.secondary)
        }
    }
}

@Preview
@Composable
private fun EnterprisePreview() {
    OctopTheme(dark = true) {
        Enterprise(
            EnterpriseDiscovery(offer = true, isEnterprise = true, active = false, canManage = true, organizationName = "Acme", planName = null, pricingUrl = null),
            onBack = {},
            onPlans = {},
        )
    }
}
