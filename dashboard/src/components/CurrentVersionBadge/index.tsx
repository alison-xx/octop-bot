import { useBranding } from "../../context/branding";
import { useTranslation } from "react-i18next";
import { useNavigate } from "react-router-dom";
import { Tooltip } from "antd";
import cx from "classnames";
import { useUpdateStatus } from "../../hooks/useUpdateStatus";
import { useCurrentUser } from "../../hooks/useCurrentUser";
import { userCan } from "../../utils/permissions";
import { OCTOP_VERSION } from "../../octopVersion";
import styles from "./index.module.less";

interface CurrentVersionBadgeProps {
  isMobile?: boolean;
}

export default function CurrentVersionBadge({
  isMobile,
}: CurrentVersionBadgeProps) {
  const { t } = useTranslation();
  const { show_version } = useBranding();
  const navigate = useNavigate();
  const user = useCurrentUser();
  const { status } = useUpdateStatus();

  // The badge shows the upstream Octop version; updates follow Octop Bot's
  // own current_version, which the tooltip names so both stay readable.
  const botVersion = status?.current_version;
  if (!show_version || !botVersion) return null;

  const canUpdate = userCan(user, "update");
  const versions = { octop: OCTOP_VERSION, bot: botVersion };
  const tooltip = canUpdate
    ? t("header.octopVersionAdmin", versions)
    : t("header.octopVersion", versions);
  const label = `v${OCTOP_VERSION}`;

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
