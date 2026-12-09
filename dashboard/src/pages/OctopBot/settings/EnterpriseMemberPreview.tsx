import { Modal, Spin } from "antd";
import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import {
  enterpriseUsageApi,
  type EnterpriseDepartment,
  type EnterpriseMember,
  type MemberPreview,
  type MemberPreviewItem,
} from "../../../api/modules/botEnterprise";
import styles from "./SettingsEnterprise.module.less";

type T = (key: string, data?: Record<string, unknown>) => string;
/** Display names of departments and members, by id. */
export type Names = Partial<Record<string, Map<string, string>>>;

/** Why the member has, or lacks, one item: its matching rules, or why none applies. */
export function previewReason(
  item: MemberPreviewItem,
  t: T,
  names: Names,
): string {
  if (item.source !== "rules")
    return t(`botSettings.enterprise.preview.source.${item.source}`);
  return item.rules
    .map((rule) =>
      t("botSettings.enterprise.preview.rule", {
        subject: [
          t(`botSettings.enterprise.rules.subjects.${rule.subject_type}`),
          rule.subject_type === "org"
            ? ""
            : rule.subject_type === "role"
            ? t(`botSettings.enterprise.rules.roles.${rule.subject_id}`, {
                defaultValue: rule.subject_id,
              })
            : names[rule.subject_type]?.get(rule.subject_id) ?? rule.subject_id,
        ]
          .filter(Boolean)
          .join(" "),
        mode: t(`botSettings.enterprise.rules.modes.${rule.mode}`),
      }),
    )
    .join("；");
}

function Section({
  title,
  items,
  names,
}: {
  title: string;
  items: MemberPreviewItem[];
  names: Names;
}) {
  const { t } = useTranslation();
  return (
    <>
      <h4>{title}</h4>
      <ul className={styles.previewList}>
        {items.length === 0 ? (
          <li>{t("botSettings.enterprise.preview.empty")}</li>
        ) : (
          items.map((item) => (
            <li key={item.key} data-hidden={item.visible ? undefined : ""}>
              <span>
                {item.name}
                <small>{previewReason(item, t, names)}</small>
              </span>
              <small>
                {[
                  t(
                    item.visible
                      ? "botSettings.enterprise.preview.visible"
                      : "botSettings.enterprise.preview.hidden",
                  ),
                  item.visible && item.mode && item.mode !== "denied"
                    ? t(`botSettings.enterprise.rules.modes.${item.mode}`)
                    : null,
                  item.knowledge_permission
                    ? t(
                        `botSettings.enterprise.preview.permission.${item.knowledge_permission}`,
                      )
                    : null,
                ]
                  .filter(Boolean)
                  .join(" · ")}
              </small>
            </li>
          ))
        )}
      </ul>
    </>
  );
}

/** "Preview as member": the company's models, Bots and knowledge as one member gets them. */
export default function EnterpriseMemberPreview({
  member,
  departments,
  members,
  onClose,
}: {
  member: { id: number; name: string } | null;
  departments: EnterpriseDepartment[];
  members: EnterpriseMember[];
  onClose: () => void;
}) {
  const { t } = useTranslation();
  const [preview, setPreview] = useState<MemberPreview | null>(null);
  const [failed, setFailed] = useState(false);
  const names: Names = {
    department: new Map(departments.map((d) => [d.department_id, d.name])),
    user: new Map(
      members.map((m) => [String(m.id), m.display_name || m.username]),
    ),
  };

  useEffect(() => {
    setPreview(null);
    setFailed(false);
    if (!member) return;
    let alive = true;
    enterpriseUsageApi.preview(member.id).then(
      (p) => alive && setPreview(p),
      () => alive && setFailed(true),
    );
    return () => {
      alive = false;
    };
  }, [member]);

  const modelName = (key: string | null) =>
    preview?.models.find((m) => m.key === key)?.name ?? key;

  return (
    <Modal
      open={member !== null}
      onCancel={onClose}
      footer={null}
      title={t("botSettings.enterprise.preview.title", {
        name: member?.name ?? "",
      })}
      width={560}
    >
      {failed ? (
        <p>{t("botSettings.enterprise.preview.loadFailed")}</p>
      ) : !preview ? (
        <Spin />
      ) : (
        <>
          <p>
            {preview.default_model
              ? t("botSettings.enterprise.preview.defaultModel", {
                  model: modelName(preview.default_model),
                })
              : t("botSettings.enterprise.preview.noDefault")}
          </p>
          <Section
            title={t("botSettings.enterprise.preview.models")}
            items={preview.models}
            names={names}
          />
          <Section
            title={t("botSettings.enterprise.preview.bots")}
            items={preview.bots}
            names={names}
          />
          <Section
            title={t("botSettings.enterprise.preview.knowledge")}
            items={preview.knowledge}
            names={names}
          />
          <Section
            title={t("botSettings.enterprise.preview.connectors")}
            items={preview.connectors ?? []}
            names={names}
          />
        </>
      )}
    </Modal>
  );
}
