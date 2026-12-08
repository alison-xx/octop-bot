import { useTranslation } from "react-i18next";
import { useNavigate } from "react-router-dom";
import { Tooltip } from "antd";
import cx from "classnames";
import { useUpdateStatus } from "../../hooks/useUpdateStatus";
import { useCurrentUser } from "../../hooks/useCurrentUser";
import { userCan } from "../../utils/permissions";
import styles from "./index.module.less";

// Upstream Octop version, injected by vite.config.ts (undefined under vitest).
declare const OCTOP_VERSION: string | undefined;

interface CurrentVersionBadgeProps {
  isMobile?: boolean;
}

export default function CurrentVersionBadge({
  isMobile,
}: CurrentVersionBadgeProps) {
  const { t } = useTranslation();
  const navigate = useNavigate();
  const user = useCurrentUser();
  const { status } = useUpdateStatus();

  // The Octop shell shows the upstream Octop version; update checks keep
  // using Octop Bot's own current_version.
  const version =
    typeof OCTOP_VERSION === "string" && status?.current_version
      ? OCTOP_VERSION
      : status?.current_version;
  if (!version) return null;

  const canUpdate = userCan(user, "update");
  const tooltip = canUpdate
    ? t("header.currentVersionAdmin", { version })
    : t("header.currentVersion", { version });
  const label = `v${version}`;

  if (canUpdate) {
    return (
      <Tooltip title={tooltip} mouseEnterDelay={0.35}>
        <button
          type="button"
          className={cx(
            styles.versionBadge,
            isMobile && styles.versionBadgeMobile,
            styles.versionBadgeClickable,
          )}
          onClick={() => navigate("/admin/advanced?tab=updates")}
          aria-label={tooltip}
        >
          {label}
        </button>
      </Tooltip>
    );
  }

  return (
    <Tooltip title={tooltip} mouseEnterDelay={0.35}>
      <span
        className={cx(
          styles.versionBadge,
          isMobile && styles.versionBadgeMobile,
        )}
        aria-label={tooltip}
      >
        {label}
      </span>
    </Tooltip>
  );
}
