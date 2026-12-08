import SettingsEnterpriseLicense from "./SettingsEnterpriseLicense";
import SettingsEnterpriseMembers from "./SettingsEnterpriseMembers";
import SettingsEnterpriseOffer from "./SettingsEnterpriseOffer";

/**
 * The enterprise section: the company's directory on its own instance, else the plan offer.
 * A private deployment also shows its seat license.
 */
export default function SettingsEnterprise({
  mode,
  license = false,
}: {
  mode: "manage" | "offer";
  /** A private deployment: show its seat license. */
  license?: boolean;
}) {
  if (mode === "offer") return <SettingsEnterpriseOffer />;
  return (
    <>
      {license && <SettingsEnterpriseLicense />}
      <SettingsEnterpriseMembers />
    </>
  );
}
