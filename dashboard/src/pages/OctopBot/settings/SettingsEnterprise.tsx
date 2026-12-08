import SettingsEnterpriseMembers from "./SettingsEnterpriseMembers";
import SettingsEnterpriseOffer from "./SettingsEnterpriseOffer";

/**
 * The enterprise section: the company's directory on its own instance, else the plan offer.
 */
export default function SettingsEnterprise({
  mode,
}: {
  mode: "manage" | "offer";
}) {
  if (mode === "offer") return <SettingsEnterpriseOffer />;
  return <SettingsEnterpriseMembers />;
}
