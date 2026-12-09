import { useState } from "react";
import TabBar from "../../../components/TabLabel/TabBar";
import { useCurrentUser } from "../../../hooks/useCurrentUser";
import { userCanKey } from "../../../utils/permissions";
import SettingsEnterpriseBots from "./SettingsEnterpriseBots";
import SettingsEnterpriseComputers from "./SettingsEnterpriseComputers";
import SettingsEnterpriseAudit from "./SettingsEnterpriseAudit";
import SettingsEnterpriseConnectors from "./SettingsEnterpriseConnectors";
import SettingsEnterpriseInvites from "./SettingsEnterpriseInvites";
import SettingsEnterpriseHandover from "./SettingsEnterpriseHandover";
import SettingsEnterpriseKnowledge from "./SettingsEnterpriseKnowledge";
import SettingsEnterpriseLicense from "./SettingsEnterpriseLicense";
import SettingsEnterpriseMembers from "./SettingsEnterpriseMembers";
import SettingsEnterpriseModels from "./SettingsEnterpriseModels";
import SettingsEnterpriseOffer from "./SettingsEnterpriseOffer";
import SettingsEnterprisePolicies from "./SettingsEnterprisePolicies";
import SettingsEnterpriseSecrets from "./SettingsEnterpriseSecrets";
import SettingsEnterpriseUsage from "./SettingsEnterpriseUsage";

type Tab =
  | "members"
  | "invites"
  | "models"
  | "bots"
  | "audit"
  | "knowledge"
  | "policies"
  | "computers"
  | "usage"
  | "connectors"
  | "handover"
  | "secrets"
  | "license";

const TABS = [
  {
    key: "members",
    labelKey: "botSettings.enterprise.tabs.members",
    permission: "org.members",
  },
  {
    // Private deployments: invite links and accounts waiting for approval.
    key: "invites",
    labelKey: "botSettings.enterprise.tabs.invites",
    permission: "org.members",
  },
  {
    key: "models",
    labelKey: "botSettings.enterprise.tabs.models",
    permission: "org.models",
  },
  {
    key: "bots",
    labelKey: "botSettings.enterprise.tabs.bots",
    permission: "org.bots",
  },
  {
    // The log needs org.audit; the data switches on the same page need only org.policies.
    key: "audit",
    labelKey: "botSettings.enterprise.tabs.audit",
    permission: ["org.audit", "org.policies"],
  },
  {
    key: "knowledge",
    labelKey: "botSettings.enterprise.tabs.knowledge",
    permission: "org.knowledge",
  },
  {
    key: "policies",
    labelKey: "botSettings.enterprise.tabs.policies",
    permission: "org.policies",
  },
  {
    key: "computers",
    labelKey: "botSettings.enterprise.tabs.computers",
    permission: "org.computers",
  },
  {
    // Token usage needs org.usage; the member quotas on the same page need org.quota.
    key: "usage",
    labelKey: "botSettings.enterprise.tabs.usage",
    permission: ["org.usage", "org.quota"],
  },
  {
    key: "connectors",
    labelKey: "botSettings.enterprise.tabs.connectors",
    permission: "org.connectors",
  },
  {
    key: "handover",
    labelKey: "botSettings.enterprise.tabs.handover",
    permission: "org.handover",
  },
  {
    // Write-only environment variables for Bots' scripts on this instance.
    key: "secrets",
    labelKey: "botSettings.enterprise.tabs.secrets",
    permission: "org.connectors",
  },
  {
    // Private deployments only: the seat license installed on this instance.
    key: "license",
    labelKey: "botSettings.enterprise.tabs.license",
    permission: "org.overview",
  },
] as const;

/**
 * The enterprise section: on the company's own instance its management pages, one tab per
 * permission the member holds; elsewhere the plan offer.
 */
export default function SettingsEnterprise({
  mode,
  license = false,
}: {
  mode: "manage" | "offer";
  /** A private deployment: offer the seat license and invite tabs. */
  license?: boolean;
}) {
  const user = useCurrentUser();
  const tabs = TABS.filter(
    (tab) =>
      // License and invite links belong to a private deployment; Lynxce admits members
      // of a hosted company.
      ((tab.key !== "license" && tab.key !== "invites") || license) &&
      // Cloud computers run on the hosted edition only.
      (tab.key !== "computers" || !license) &&
      (!user || userCanKey(user, tab.permission)),
  );
  const [picked, setPicked] = useState<Tab>("members");
  if (mode === "offer") return <SettingsEnterpriseOffer />;
  const active = tabs.some((tab) => tab.key === picked)
    ? picked
    : tabs[0]?.key ?? "members";
  return (
    <>
      {tabs.length > 1 && (
        <TabBar tabs={tabs} activeKey={active} onChange={setPicked} plain />
      )}
      {active === "audit" ? (
        <SettingsEnterpriseAudit />
      ) : active === "invites" ? (
        <SettingsEnterpriseInvites />
      ) : active === "models" ? (
        <SettingsEnterpriseModels />
      ) : active === "bots" ? (
        <SettingsEnterpriseBots />
      ) : active === "knowledge" ? (
        <SettingsEnterpriseKnowledge />
      ) : active === "policies" ? (
        <SettingsEnterprisePolicies />
      ) : active === "computers" ? (
        <SettingsEnterpriseComputers />
      ) : active === "usage" ? (
        <SettingsEnterpriseUsage quotas={!license} />
      ) : active === "connectors" ? (
        <SettingsEnterpriseConnectors />
      ) : active === "handover" ? (
        <SettingsEnterpriseHandover />
      ) : active === "secrets" ? (
        <SettingsEnterpriseSecrets />
      ) : active === "license" ? (
        <SettingsEnterpriseLicense />
      ) : (
        <SettingsEnterpriseMembers />
      )}
    </>
  );
}
