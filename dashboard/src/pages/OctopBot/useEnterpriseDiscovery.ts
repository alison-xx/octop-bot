import { useEffect, useState } from "react";
import {
  botEnterpriseApi,
  type EnterpriseDiscovery,
} from "../../api/modules/botEnterprise";
import { useBotServerInfo } from "./useBotServerInfo";

let pending: Promise<EnterpriseDiscovery | null> | null = null;

/**
 * Whether this account has an active enterprise plan, on a cloud server that
 * offers them. ``undefined`` while loading, ``null`` when not offered or unknown.
 */
export function useEnterpriseDiscovery():
  | EnterpriseDiscovery
  | null
  | undefined {
  const offered = useBotServerInfo()?.capabilities?.enterprise_offer;
  const [value, setValue] = useState<EnterpriseDiscovery | null | undefined>();
  useEffect(() => {
    if (!offered) {
      setValue(offered === false ? null : undefined);
      return;
    }
    let live = true;
    pending ??= botEnterpriseApi
      .discover()
      .catch(() => null)
      .finally(() => {
        // Lynxce's answer is cached on the server; a later mount asks again.
        setTimeout(() => (pending = null), 30_000);
      });
    void pending.then((next) => live && setValue(next));
    return () => {
      live = false;
    };
  }, [offered]);
  return value;
}
