import { useEffect, useMemo, useState } from "react";
import {
  Button,
  Drawer,
  Empty,
  Input,
  Popconfirm,
  Spin,
  Switch,
  Tooltip,
} from "antd";
import { ArrowLeft, Plus, Search } from "lucide-react";
import { useTranslation } from "react-i18next";
import {
  connectorsApi,
  type ConnectorCatalogEntry,
  type ConnectorInstance,
} from "../../../api/modules/connectors";
import { octopBotApi, type WorkspaceBot } from "../../../api/modules/octopBot";
import { message } from "@/utils/antdMessage";
import { apiErrorMessage } from "../../../utils/apiError";
import { ConnectorConfigDrawer } from "../../Agent/Connectors";
import { ConnectorInstanceCard } from "../../Agent/Connectors/ConnectorInstanceCard";
import { CustomMcpDrawer } from "../../Agent/Connectors/CustomMcpDrawer";
import { notifyConnectorsChanged } from "../../Agent/Connectors/customMcpUtils";
import { OctopCardGrid } from "../../../components/OctopCard";
import { ConnectorLogo } from "../../Agent/Connectors/connectorDefs";
import { connectorCategoryOptions } from "../../Agent/Connectors/connectorCategories";
import { useConnectorInstances } from "../../Agent/Connectors/useConnectors";
import { BotCharacter } from "../BotCharacter";
import styles from "./SettingsCenter.module.less";

/** Shown first when nothing is searched or filtered; missing kinds are skipped. */
const FEATURED = [
  "tencent-docs",
  "qq-mail",
  "notion",
  "github",
  "linear",
  "tencent-meeting",
];
const SECTION_PREVIEW = 6;
const CONNECTED = "__connected__";

/** Read-only works for connectors served over MCP, not in-process adapters. */
function supportsReadOnly(entry: ConnectorCatalogEntry): boolean {
  return entry.mcp_mode === "remote" || entry.mcp_mode === "internal";
}

function ConnectorTile({
  entry,
  instances,
  onConnect,
  onManage,
}: {
  entry: ConnectorCatalogEntry;
  instances: ConnectorInstance[];
  onConnect: () => void;
  onManage: () => void;
}) {
  const { t } = useTranslation();
  const connected = instances.length > 0;
  const available = entry.phase === "available";
  const status = connected
    ? [
        instances.length > 1
          ? t("botSettings.connectors.connectedCount", {
              count: instances.length,
            })
          : t("botSettings.connectors.connected"),
        instances.some((i) => i.read_only) &&
          t("botSettings.connectors.readOnly"),
        instances.every((i) => i.status !== "active") &&
          t("botSettings.connectors.paused"),
      ]
        .filter(Boolean)
        .join(" · ")
    : entry.description;
  return (
    <div
      className={styles.connectorTile}
      data-connected={connected || undefined}
    >
      <ConnectorLogo
        kind={entry.kind}
        icon={entry.icon}
        size={34}
        name={entry.name}
        color={entry.color}
      />
      <span className={styles.connectorText}>
        <strong>{entry.name}</strong>
        <small data-ok={connected || undefined}>{status}</small>
      </span>
      <Button
        shape="round"
        disabled={!available}
        type={connected ? "default" : "text"}
        className={styles.connectorAction}
        onClick={connected ? onManage : onConnect}
      >
        {!available
          ? t("botSettings.connectors.soon")
          : connected
          ? t("botSettings.connectors.manage")
          : t("botSettings.connectors.connect")}
      </Button>
    </div>
  );
}

/** One connected account: on/off, read-only, which Bots, edit, disconnect. */
function InstancePanel({
  entry,
  instance,
  bots,
  onChanged,
  onEdit,
}: {
  entry: ConnectorCatalogEntry;
  instance: ConnectorInstance;
  bots: WorkspaceBot[];
  onChanged: () => void;
  onEdit: () => void;
}) {
  const { t } = useTranslation();
  const [busy, setBusy] = useState<string | null>(null);
  const off = new Set(instance.off_for_agents ?? []);
  const patch = async (
    key: string,
    body: Parameters<typeof connectorsApi.patchInstance>[1],
  ) => {
    setBusy(key);
    try {
      await connectorsApi.patchInstance(instance.instance_id, body);
      onChanged();
    } catch (error) {
      message.error(
        apiErrorMessage(error, t("botSettings.connectors.saveFailed"), t),
      );
    } finally {
      setBusy(null);
    }
  };
  const remove = async () => {
    setBusy("delete");
    try {
      await connectorsApi.deleteInstance(instance.instance_id);
      onChanged();
    } catch (error) {
      message.error(
        apiErrorMessage(error, t("botSettings.connectors.saveFailed"), t),
      );
    } finally {
      setBusy(null);
    }
  };
  const manageable = instance.can_manage !== false;
  return (
    <section className={styles.instancePanel}>
      <header>
        <strong>{instance.display_name}</strong>
        {manageable && (
          <Switch
            size="small"
            checked={instance.status === "active"}
            loading={busy === "status"}
            aria-label={t("botSettings.connectors.enabled")}
            onChange={(on) =>
              void patch("status", { status: on ? "active" : "disabled" })
            }
          />
        )}
      </header>
      {supportsReadOnly(entry) && manageable && (
        <div className={styles.instanceRow}>
          <span>
            {t("botSettings.connectors.readOnly")}
            <small>
              {instance.read_only
                ? t("botSettings.connectors.readOnlyOn", {
                    count: instance.read_only_tool_count ?? 0,
                  })
                : t("botSettings.connectors.readOnlyHint")}
            </small>
          </span>
          <Switch
            checked={Boolean(instance.read_only)}
            loading={busy === "read_only"}
            aria-label={t("botSettings.connectors.readOnly")}
            onChange={(on) => void patch("read_only", { read_only: on })}
          />
        </div>
      )}
      {manageable && bots.length > 0 && (
        <div className={styles.instanceBots}>
          <h3>{t("botSettings.connectors.whichBots")}</h3>
          {bots.map((bot) => (
            <div key={bot.agent_id} className={styles.instanceRow}>
              <span className={styles.instanceBot}>
                <BotCharacter bot={bot} size={22} badges={false} />
                {bot.name}
              </span>
              <Switch
                size="small"
                checked={!off.has(bot.agent_id)}
                loading={busy === "bot:" + bot.agent_id}
                aria-label={t("botSettings.connectors.botUses", {
                  name: bot.name,
                })}
                onChange={(on) => {
                  const next = new Set(off);
                  if (on) next.delete(bot.agent_id);
                  else next.add(bot.agent_id);
                  void patch("bot:" + bot.agent_id, {
                    off_for_agents: [...next],
                  });
                }}
              />
            </div>
          ))}
          <small className={styles.muted}>
            {t("botSettings.connectors.whichBotsHint")}
          </small>
        </div>
      )}
      {manageable && (
        <footer>
          <Button onClick={onEdit}>{t("botSettings.connectors.edit")}</Button>
          <Popconfirm
            title={t("botSettings.connectors.disconnectTitle", {
              name: instance.display_name,
            })}
            description={t("botSettings.connectors.disconnectBody")}
            okText={t("botSettings.connectors.disconnect")}
            okButtonProps={{ danger: true }}
            onConfirm={() => void remove()}
          >
            <Button danger loading={busy === "delete"}>
              {t("botSettings.connectors.disconnect")}
            </Button>
          </Popconfirm>
        </footer>
      )}
    </section>
  );
}

export default function SettingsConnectors() {
  const { t } = useTranslation();
  const { catalog, instances, loading, refresh } = useConnectorInstances();
  const [bots, setBots] = useState<WorkspaceBot[]>([]);
  const [query, setQuery] = useState("");
  const [category, setCategory] = useState("");
  const [config, setConfig] = useState<{
    entry: ConnectorCatalogEntry;
    instance: ConnectorInstance | null;
  } | null>(null);
  const [managing, setManaging] = useState<string | null>(null);
  const [custom, setCustom] = useState(false);
  // Upstream's custom MCP editor: sharing lives in its form.
  const [customDrawer, setCustomDrawer] = useState<{
    serverName: string | null;
    avatarUrl: string | null;
  } | null>(null);

  useEffect(() => {
    let live = true;
    octopBotApi.workspace().then(
      (workspace) => live && setBots(workspace.bots),
      () => undefined,
    );
    return () => {
      live = false;
    };
  }, []);

  // Esc closes the drawer even when focus has left it (antd only listens inside).
  useEffect(() => {
    if (!managing || config) return;
    const keydown = (event: KeyboardEvent) => {
      if (event.key === "Escape" && !event.isComposing) setManaging(null);
    };
    window.addEventListener("keydown", keydown);
    return () => window.removeEventListener("keydown", keydown);
  }, [managing, config]);

  const byKind = useMemo(() => {
    const map = new Map<string, ConnectorInstance[]>();
    for (const instance of instances) {
      const list = map.get(instance.kind) ?? [];
      list.push(instance);
      map.set(instance.kind, list);
    }
    return map;
  }, [instances]);
  const connectedCount = catalog.filter((e) => byKind.has(e.kind)).length;
  const categories = connectorCategoryOptions(
    catalog.map((e) => e.category ?? "").filter(Boolean),
    (c) => t(`connectors.category.${c}`, { defaultValue: c }),
    t("botSettings.connectors.all"),
  );
  const words = query.trim().toLowerCase();
  const matches = (entry: ConnectorCatalogEntry) =>
    !words ||
    [entry.name, entry.kind, entry.description]
      .join(" ")
      .toLowerCase()
      .includes(words);
  const filtered = catalog.filter(
    (entry) =>
      matches(entry) &&
      (category === "" ||
        (category === CONNECTED
          ? byKind.has(entry.kind)
          : entry.category === category)),
  );
  const tile = (entry: ConnectorCatalogEntry) => (
    <ConnectorTile
      key={entry.kind}
      entry={entry}
      instances={byKind.get(entry.kind) ?? []}
      onConnect={() => setConfig({ entry, instance: null })}
      onManage={() => setManaging(entry.kind)}
    />
  );
  const customInstances = byKind.get("custom-mcp") ?? [];
  const afterCustomSaved = async () => {
    await refresh();
    notifyConnectorsChanged();
  };
  const managedEntry = catalog.find((e) => e.kind === managing) ?? null;
  const managedInstances = managing ? byKind.get(managing) ?? [] : [];

  if (custom)
    return (
      <div className={styles.connectorsPage}>
        <Button
          type="text"
          icon={<ArrowLeft size={15} />}
          onClick={() => {
            setCustom(false);
            refresh();
          }}
        >
          {t("botSettings.connectors.backToCatalog")}
        </Button>
        <div className={styles.connectorToolbar}>
          <Button
            type="primary"
            icon={<Plus size={15} />}
            onClick={() =>
              setCustomDrawer({ serverName: null, avatarUrl: null })
            }
          >
            {t("connectors.addCustom")}
          </Button>
        </div>
        {customInstances.length === 0 ? (
          <Empty
            image={Empty.PRESENTED_IMAGE_SIMPLE}
            description={t("connectors.customEmpty")}
          />
        ) : (
          <OctopCardGrid>
            {customInstances.map((instance) => (
              <ConnectorInstanceCard
                key={instance.instance_id}
                instance={instance}
                catalogEntry={undefined}
                onEdit={(item) =>
                  setCustomDrawer({
                    serverName: item.mcp_server_name,
                    avatarUrl: item.avatar_url ?? null,
                  })
                }
                onChanged={afterCustomSaved}
              />
            ))}
          </OctopCardGrid>
        )}
        <CustomMcpDrawer
          open={customDrawer !== null}
          serverName={customDrawer?.serverName ?? null}
          avatarUrl={customDrawer?.avatarUrl ?? null}
          onClose={() => setCustomDrawer(null)}
          onSaved={afterCustomSaved}
        />
      </div>
    );

  const featured = FEATURED.map((kind) =>
    catalog.find((entry) => entry.kind === kind),
  ).filter((entry): entry is ConnectorCatalogEntry => Boolean(entry));

  return (
    <div className={styles.connectorsPage}>
      <div className={styles.connectorToolbar}>
        <Input
          allowClear
          prefix={<Search size={15} aria-hidden="true" />}
          placeholder={t("botSettings.connectors.search")}
          aria-label={t("botSettings.connectors.search")}
          value={query}
          onChange={(e) => setQuery(e.target.value)}
        />
        <Tooltip title={t("botSettings.connectors.customHint")}>
          <Button icon={<Plus size={15} />} onClick={() => setCustom(true)}>
            {t("botSettings.connectors.custom")}
          </Button>
        </Tooltip>
      </div>
      <div
        className={styles.chips}
        role="group"
        aria-label={t("botSettings.connectors.filter")}
      >
        {categories.length > 0 &&
          [
            categories[0],
            {
              value: CONNECTED,
              label: t("botSettings.connectors.connectedFilter", {
                count: connectedCount,
              }),
            },
            ...categories.slice(1),
          ].map((option) => (
            <button
              key={option.value || "all"}
              type="button"
              aria-pressed={category === option.value}
              onClick={() => setCategory(option.value)}
            >
              {option.label}
            </button>
          ))}
      </div>

      {loading && catalog.length === 0 ? (
        <Spin className={styles.center} />
      ) : words || category ? (
        filtered.length ? (
          <div className={styles.connectorGrid}>{filtered.map(tile)}</div>
        ) : (
          <Empty
            description={
              category === CONNECTED && !words
                ? t("botSettings.connectors.noneConnected")
                : t("botSettings.noResults")
            }
          />
        )
      ) : (
        <>
          {featured.length > 0 && (
            <section className={styles.connectorSection}>
              <h3>{t("botSettings.connectors.featured")}</h3>
              <div className={styles.connectorGrid}>{featured.map(tile)}</div>
            </section>
          )}
          {categories.slice(1).map((option) => {
            const list = catalog.filter((e) => e.category === option.value);
            return (
              <section key={option.value} className={styles.connectorSection}>
                <div className={styles.connectorSectionHead}>
                  <h3>{option.label}</h3>
                  {list.length > SECTION_PREVIEW && (
                    <button
                      type="button"
                      onClick={() => setCategory(option.value)}
                    >
                      {t("botSettings.connectors.seeAll", {
                        count: list.length,
                      })}
                    </button>
                  )}
                </div>
                <div className={styles.connectorGrid}>
                  {list.slice(0, SECTION_PREVIEW).map(tile)}
                </div>
              </section>
            );
          })}
        </>
      )}

      <Drawer
        open={Boolean(managedEntry)}
        onClose={() => setManaging(null)}
        width={420}
        title={
          managedEntry && (
            <span className={styles.drawerTitle}>
              <ConnectorLogo
                kind={managedEntry.kind}
                icon={managedEntry.icon}
                size={28}
                name={managedEntry.name}
                color={managedEntry.color}
              />
              {managedEntry.name}
            </span>
          )
        }
        destroyOnHidden
      >
        {managedEntry && (
          <div className={styles.instanceList}>
            <p className={styles.muted}>{managedEntry.description}</p>
            {managedInstances.map((instance) => (
              <InstancePanel
                key={instance.instance_id}
                entry={managedEntry}
                instance={instance}
                bots={bots}
                onChanged={refresh}
                onEdit={() => setConfig({ entry: managedEntry, instance })}
              />
            ))}
            {managedInstances.length === 0 && (
              <Empty description={t("botSettings.connectors.noneConnected")} />
            )}
            <Button
              icon={<Plus size={15} />}
              onClick={() => setConfig({ entry: managedEntry, instance: null })}
            >
              {t("botSettings.connectors.addAccount")}
            </Button>
          </div>
        )}
      </Drawer>

      <ConnectorConfigDrawer
        open={Boolean(config)}
        entry={config?.entry ?? null}
        instance={config?.instance ?? null}
        onClose={() => setConfig(null)}
        onSaved={(created) => {
          setConfig(null);
          refresh();
          if (created) setManaging(created.kind);
        }}
      />
    </div>
  );
}
