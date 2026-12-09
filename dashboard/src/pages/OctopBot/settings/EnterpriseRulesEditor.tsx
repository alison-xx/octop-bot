import { Button, Checkbox, Select } from "antd";
import { Plus, X } from "lucide-react";
import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import {
  enterpriseApi,
  enterpriseDistributionApi,
  type AssignmentMode,
  type AssignmentPreview,
  type AssignmentRule,
  type AssignmentSubject,
} from "../../../api/modules/botEnterprise";
import { userGroupsApi } from "../../../api/modules/userGroups";
import styles from "./SettingsEnterprise.module.less";

const SUBJECTS: AssignmentSubject[] = [
  "org",
  "department",
  "group",
  "role",
  "user",
];
const MODES: AssignmentMode[] = ["available", "default", "required", "denied"];
export const ROLES = ["user", "org_admin", "org_owner"];

interface Option {
  value: string;
  label: string;
}

interface Choices {
  department: Option[];
  group: Option[];
  user: Option[];
}

/** Departments, groups and members to pick from; each list may be empty without access. */
export function useChoices(): Choices {
  const [choices, setChoices] = useState<Choices>({
    department: [],
    group: [],
    user: [],
  });
  useEffect(() => {
    let live = true;
    void Promise.all([
      enterpriseApi.departments().catch(() => []),
      userGroupsApi.list().catch(() => []),
      enterpriseApi.members().catch(() => []),
    ]).then(([departments, groups, members]) => {
      if (!live) return;
      setChoices({
        department: departments.map((d) => ({
          value: d.department_id,
          label: d.name,
        })),
        group: groups.map((g) => ({ value: g.user_group_id, label: g.name })),
        user: members.map((m) => ({
          value: String(m.id),
          label: m.display_name || m.username,
        })),
      });
    });
    return () => {
      live = false;
    };
  }, []);
  return choices;
}

/** A rule is ready to save once it names its subject. */
export function rulesComplete(rules: AssignmentRule[]): boolean {
  return rules.every((r) => r.subject_type === "org" || r.subject_id !== "");
}

const GRANT_MODES = ["edit", "manage"] as const;

/**
 * Who gets one resource, and how: rows of subject + mode, with a live count of the members
 * the rules would reach. ``resourceType`` is the backend's (model, expert, …).
 *
 * With ``grants`` the rows name who may edit or manage a knowledge base instead: the mode
 * column holds edit / manage, departments always reach their sub-departments, no preview.
 *
 * With ``closed`` a member no rule names does not get the resource (a company connector),
 * so the preview counts them as hidden rather than open.
 */
export default function EnterpriseRulesEditor({
  resourceType,
  rules,
  onChange,
  grants = false,
  closed = false,
}: {
  resourceType: string;
  rules: AssignmentRule[];
  onChange: (rules: AssignmentRule[]) => void;
  grants?: boolean;
  closed?: boolean;
}) {
  const { t } = useTranslation();
  const modeOptions = grants
    ? GRANT_MODES.map((m) => ({
        value: m as string,
        label: t(`botSettings.enterprise.knowledge.permissions.${m}`),
      }))
    : MODES.map((m) => ({
        value: m as string,
        label: t(`botSettings.enterprise.rules.modes.${m}`),
      }));
  const choices = useChoices();
  const [preview, setPreview] = useState<AssignmentPreview | null>(null);
  const roleOptions = ROLES.map((role) => ({
    value: role,
    label: t(`botSettings.enterprise.rules.roles.${role}`),
  }));

  useEffect(() => {
    if (grants || !rulesComplete(rules)) return;
    let live = true;
    const timer = window.setTimeout(() => {
      enterpriseDistributionApi
        .preview(resourceType, rules)
        .then((next) => live && setPreview(next))
        .catch(() => live && setPreview(null));
    }, 250);
    return () => {
      live = false;
      window.clearTimeout(timer);
    };
  }, [grants, resourceType, rules]);

  const update = (index: number, change: Partial<AssignmentRule>) =>
    onChange(rules.map((r, i) => (i === index ? { ...r, ...change } : r)));

  return (
    <div className={styles.rules}>
      {rules.length === 0 && (
        <p className={styles.rulesEmpty}>
          {t("botSettings.enterprise.rules.empty")}
        </p>
      )}
      {rules.map((rule, index) => (
        <div key={index} className={styles.rule}>
          <Select
            aria-label={t("botSettings.enterprise.rules.subject")}
            value={rule.subject_type}
            style={{ width: 110 }}
            options={SUBJECTS.map((s) => ({
              value: s,
              label: t(`botSettings.enterprise.rules.subjects.${s}`),
            }))}
            onChange={(subject_type: AssignmentSubject) =>
              update(index, { subject_type, subject_id: "" })
            }
          />
          {rule.subject_type !== "org" && (
            <Select
              aria-label={t("botSettings.enterprise.rules.who")}
              showSearch
              optionFilterProp="label"
              value={rule.subject_id || undefined}
              placeholder={t("botSettings.enterprise.rules.pick")}
              style={{ flex: 1, minWidth: 140 }}
              options={
                rule.subject_type === "role"
                  ? roleOptions
                  : choices[rule.subject_type]
              }
              onChange={(subject_id: string) => update(index, { subject_id })}
            />
          )}
          <Select
            aria-label={t("botSettings.enterprise.rules.mode")}
            value={rule.mode as string}
            style={{ width: 110 }}
            options={modeOptions}
            onChange={(mode: string) =>
              update(index, { mode: mode as AssignmentMode })
            }
          />
          {rule.subject_type === "department" && !grants && (
            <Checkbox
              checked={rule.include_children}
              onChange={(e) =>
                update(index, { include_children: e.target.checked })
              }
            >
              {t("botSettings.enterprise.rules.children")}
            </Checkbox>
          )}
          <Button
            type="text"
            aria-label={t("botSettings.enterprise.rules.remove")}
            icon={<X size={14} aria-hidden="true" />}
            onClick={() => onChange(rules.filter((_, i) => i !== index))}
          />
        </div>
      ))}
      <Button
        type="dashed"
        icon={<Plus size={14} aria-hidden="true" />}
        onClick={() =>
          onChange([
            ...rules,
            {
              subject_type: "department",
              subject_id: "",
              mode: (grants ? "edit" : "available") as AssignmentMode,
              include_children: true,
            },
          ])
        }
      >
        {t("botSettings.enterprise.rules.add")}
      </Button>
      {!grants && preview && rulesComplete(rules) && (
        <p className={styles.preview} role="status">
          {t("botSettings.enterprise.rules.preview", {
            count: preview.total - preview.hidden - (closed ? preview.open : 0),
            total: preview.total,
          })}
          <small>
            {MODES.filter((m) => m !== "denied")
              .map((m) =>
                t(`botSettings.enterprise.rules.counts.${m}`, {
                  count: preview[m],
                }),
              )
              .concat(
                closed
                  ? []
                  : [
                      t("botSettings.enterprise.rules.counts.open", {
                        count: preview.open,
                      }),
                    ],
                t("botSettings.enterprise.rules.counts.hidden", {
                  count: preview.hidden + (closed ? preview.open : 0),
                }),
              )
              .join(" · ")}
          </small>
        </p>
      )}
    </div>
  );
}
