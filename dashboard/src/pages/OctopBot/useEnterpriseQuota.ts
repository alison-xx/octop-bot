import { useEffect, useRef, useState } from "react";
import {
  enterpriseUsageApi,
  type MyEnterpriseQuota,
} from "../../api/modules/botEnterprise";

/**
 * A company member's monthly quota on a hosted company instance, read once and again each
 * time `refresh` turns true (the account menu opening). `null` until known or when unused.
 */
export function useEnterpriseQuota(
  enabled: boolean,
  refresh: boolean,
): MyEnterpriseQuota | null {
  const [quota, setQuota] = useState<MyEnterpriseQuota | null>(null);
  const read = useRef(false);
  useEffect(() => {
    if (!enabled) {
      read.current = false;
      setQuota(null);
      return;
    }
    if (read.current && !refresh) return;
    read.current = true;
    let alive = true;
    enterpriseUsageApi.myQuota().then(
      (q) => alive && setQuota(q),
      // Keep the last reading: the menu still works without it.
      () => undefined,
    );
    return () => {
      alive = false;
    };
  }, [enabled, refresh]);
  return quota;
}
