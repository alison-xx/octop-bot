import { useState } from "react";
import TabBar from "../../../components/TabLabel/TabBar";
import { useCurrentUser } from "../../../hooks/useCurrentUser";
import { userCan } from "../../../utils/permissions";
import SettingsEnterpriseBots from "./SettingsEnterpriseBots";
import SettingsEnterpriseMembers from "./SettingsEnterpriseMembers";
import SettingsEnterpriseModels from "./SettingsEnterpriseModels";
import SettingsEnterpriseOffer from "./SettingsEnterpriseOffer";

type Tab = "members" | "models" | "bots";

const TABS = [
  {
    key: "members",
    labelKey: "botSettings.enterprise.tabs.members",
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
] as const;

/**
 * The enterprise section: on the company's own instance its management pages, one tab per
 * permission the member holds; elsewhere the plan offer.
 */
export default function SettingsEnterprise({
  mode,
}: {
  mode: "manage" | "offer";
}) {
  const user = useCurrentUser();
  const tabs = TABS.filter((tab) => !user || userCan(user, tab.permission));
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
      {active === "models" ? (
        <SettingsEnterpriseModels />
      ) : active === "bots" ? (
        <SettingsEnterpriseBots />
      ) : (
        <SettingsEnterpriseMembers />
      )}
    </>
  );
}
