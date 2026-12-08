import { Button, Modal, Spin, Switch } from "antd";
import { useCallback, useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import {
  enterpriseDistributionApi,
  type AssignmentMode,
  type AssignmentRule,
  type EnterpriseKnowledgeBase,
  type KnowledgePermission,
} from "../../../api/modules/botEnterprise";
import { message } from "@/utils/antdMessage";
import { apiErrorMessage } from "../../../utils/apiError";
import settings from "../BotClientSettings.module.less";
import EnterpriseRulesEditor, { rulesComplete } from "./EnterpriseRulesEditor";
import { ruleSummary } from "./SettingsEnterpriseModels";

type Editing = { base: EnterpriseKnowledgeBase; kind: "rules" | "grants" };

const asRules = (base: EnterpriseKnowledgeBase): AssignmentRule[] =>
  base.grants.map((g) => ({
    subject_type: g.subject_type,
    subject_id: g.subject_id,
    mode: g.permission as unknown as AssignmentMode,
    include_children: true,
  }));

/** Enterprise instance: who reads each company knowledge base, who edits it, and file access. */
export default function SettingsEnterpriseKnowledge() {
  const { t } = useTranslation();
  const [bases, setBases] = useState<EnterpriseKnowledgeBase[] | null>(null);
  const [failed, setFailed] = useState(false);
  const [editing, setEditing] = useState<Editing | null>(null);
  const [draft, setDraft] = useState<AssignmentRule[]>([]);
  const [saving, setSaving] = useState(false);
  const [busy, setBusy] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      setBases(await enterpriseDistributionApi.knowledge());
      setFailed(false);
    } catch {
      setFailed(true);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const open = (base: EnterpriseKnowledgeBase, kind: Editing["kind"]) => {
    setEditing({ base, kind });
    setDraft(kind === "rules" ? base.rules : asRules(base));
  };

  const save = async () => {
    if (!editing) return;
    setSaving(true);
    try {
      if (editing.kind === "rules") {
        await enterpriseDistributionApi.save(
          "knowledge_base",
          editing.base.id,
          draft,
        );
      } else {
        await enterpriseDistributionApi.setKnowledgeGrants(
          editing.base.id,
          draft.map((r) => ({
            subject_type: r.subject_type,
            subject_id: r.subject_id,
            permission: r.mode as unknown as KnowledgePermission,
          })),
        );
      }
      setEditing(null);
      await load();
      message.success(t("botSettings.enterprise.rules.saved"));
    } catch (error) {
      message.error(
        apiErrorMessage(error, t("botSettings.enterprise.rules.saveFailed"), t),
      );
    } finally {
      setSaving(false);
    }
  };

  const setCiteOnly = async (base: EnterpriseKnowledgeBase, on: boolean) => {
    setBusy(base.id);
    try {
      const updated = await enterpriseDistributionApi.setKnowledgeFileAccess(
        base.id,
        on ? "cite_only" : "download",
      );
      setBases((list) =>
        list ? list.map((b) => (b.id === updated.id ? updated : b)) : list,
      );
    } catch (error) {
      message.error(
        apiErrorMessage(error, t("botSettings.enterprise.rules.saveFailed"), t),
      );
    } finally {
      setBusy(null);
    }
  };

  return (
    <div className={`${settings.page} ${settings.wide}`}>
      <h2>{t("botSettings.enterprise.knowledge.title")}</h2>
      <p className={settings.description}>
        {t("botSettings.enterprise.knowledge.description")}
      </p>
      {!bases ? (
        failed ? (
          <p className={settings.description}>
            {t("botSettings.enterprise.knowledge.loadFailed")}
          </p>
        ) : (
          <Spin />
        )
      ) : (
        <div className={settings.group}>
          {bases.length === 0 ? (
            <div className={settings.row}>
              {t("botSettings.enterprise.knowledge.none")}
            </div>
          ) : (
            bases.map((base) => (
              <div key={base.id} className={settings.row}>
                <span>
                  {base.name}
                  <small>
                    {t("botSettings.enterprise.knowledge.docs", {
                      count: base.doc_count,
                    })}{" "}
                    · {ruleSummary(base.rules, t)} ·{" "}
                    {t("botSettings.enterprise.knowledge.editors", {
                      count: base.grants.length,
                    })}
                  </small>
                  <small>
                    <Switch
                      size="small"
                      checked={base.member_file_access === "cite_only"}
                      loading={busy === base.id}
                      aria-label={t(
                        "botSettings.enterprise.knowledge.citeOnly",
                      )}
                      onChange={(on) => void setCiteOnly(base, on)}
                    />{" "}
                    {t("botSettings.enterprise.knowledge.citeOnly")}
                  </small>
                </span>
                <span>
                  <Button onClick={() => open(base, "rules")}>
                    {t("botSettings.enterprise.knowledge.readers")}
                  </Button>{" "}
                  <Button onClick={() => open(base, "grants")}>
                    {t("botSettings.enterprise.knowledge.editorsButton")}
                  </Button>
                </span>
              </div>
            ))
          )}
        </div>
      )}
      <p className={settings.description}>
        {t("botSettings.enterprise.knowledge.citeOnlyHint")}
      </p>
      <Modal
        open={editing !== null}
        title={t(
          editing?.kind === "grants"
            ? "botSettings.enterprise.knowledge.grantsTitle"
            : "botSettings.enterprise.knowledge.rulesTitle",
          { name: editing?.base.name ?? "" },
        )}
        okText={t("botSettings.enterprise.rules.save")}
        cancelText={t("botSettings.enterprise.rules.cancel")}
        okButtonProps={{ disabled: !rulesComplete(draft), loading: saving }}
        onOk={save}
        onCancel={() => setEditing(null)}
        width={640}
        destroyOnHidden
      >
        <p className={settings.description} style={{ margin: "0 0 12px" }}>
          {t(
            editing?.kind === "grants"
              ? "botSettings.enterprise.knowledge.grantsHint"
              : "botSettings.enterprise.knowledge.rulesHint",
          )}
        </p>
        <EnterpriseRulesEditor
          resourceType="knowledge_base"
          rules={draft}
          onChange={setDraft}
          grants={editing?.kind === "grants"}
        />
      </Modal>
    </div>
  );
}
