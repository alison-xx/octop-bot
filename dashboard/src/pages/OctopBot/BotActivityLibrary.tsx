import { useEffect, useMemo, useState } from "react";
import { Button, Input, Popconfirm, Segmented, Spin, Switch } from "antd";
import {
  Clock,
  File,
  FileArchive,
  FileAudio,
  FileCode,
  FileImage,
  FileSpreadsheet,
  FileText,
  FileVideo,
  Presentation,
  RefreshCw,
  Search,
  Trash2,
  type LucideIcon,
} from "lucide-react";
import { useTranslation } from "react-i18next";
import { isOctopTheme } from "../../utils/desktopBridge";
import {
  botProfileApi,
  type LibraryFile,
  type UpcomingJob,
} from "../../api/modules/botProfile";
import { octopCronApi } from "../../api/modules/cronjob";
import { apiErrorMessage } from "../../utils/apiError";
import { saveBlobAsFile } from "../../utils/saveBlobAsFile";
import styles from "./BotActivityLibrary.module.less";

const FIRST = 5;
const PERIODS = ["today", "week", "older"] as const;

const KINDS: [RegExp, LucideIcon][] = [
  [/^image\//, FileImage],
  [/^video\//, FileVideo],
  [/^audio\//, FileAudio],
  [/\.(xlsx?|csv|numbers)$/i, FileSpreadsheet],
  [/\.(pptx?|key)$/i, Presentation],
  [/\.(zip|tar|gz|tgz|7z|rar)$/i, FileArchive],
  [/\.(py|js|ts|tsx|json|html|css|sh|sql|ya?ml)$/i, FileCode],
  [/^text\/|\.(pdf|docx?|md|txt|rtf|pages)$/i, FileText],
];

export function fileIcon(file: Pick<LibraryFile, "name" | "mime">) {
  const hit = KINDS.find(
    ([pattern]) => pattern.test(file.mime ?? "") || pattern.test(file.name),
  );
  return hit ? hit[1] : File;
}

async function loadJobs(agentId: string, signal: AbortSignal) {
  return (await botProfileApi.upcoming(agentId, signal))?.jobs;
}

async function loadFiles(agentId: string, signal: AbortSignal) {
  return (await botProfileApi.library(agentId, signal))?.files;
}

function useProfileList<T>(
  agentId: string,
  load: (agentId: string, signal: AbortSignal) => Promise<T[]>,
  failureKey: string,
) {
  const { t } = useTranslation();
  const [rows, setRows] = useState<T[] | null>(null);
  const [error, setError] = useState("");
  const [revision, setRevision] = useState(0);
  useEffect(() => {
    const controller = new AbortController();
    const fallback = t(failureKey);
    setError("");
    const timer = window.setTimeout(() => {
      controller.abort();
      setError(t("botProfile.loadTimeout"));
    }, 15000);
    load(agentId, controller.signal)
      .then((result) => {
        if (controller.signal.aborted) return;
        if (Array.isArray(result)) setRows(result);
        else setError(fallback);
      })
      .catch((e) => {
        if (!controller.signal.aborted)
          setError(apiErrorMessage(e, fallback, t));
      })
      .finally(() => window.clearTimeout(timer));
    return () => {
      window.clearTimeout(timer);
      controller.abort();
    };
  }, [agentId, load, failureKey, revision, t]);
  return {
    rows,
    setRows,
    error,
    setError,
    retry: () => setRevision((n) => n + 1),
  };
}

function Upcoming({
  agentId,
  canToggle,
}: {
  agentId: string;
  canToggle: boolean;
}) {
  const { t } = useTranslation();
  const {
    rows: jobs,
    setRows: setJobs,
    error,
    setError,
    retry,
  } = useProfileList(agentId, loadJobs, "cronJobs.loadFailed");
  const [all, setAll] = useState(false);
  const [changing, setChanging] = useState<string | null>(null);
  const toggle = async (job: UpcomingJob, enabled: boolean) => {
    setChanging(job.id);
    setError("");
    setJobs(
      (rows) =>
        rows?.map((row) => (row.id === job.id ? { ...row, enabled } : row)) ??
        rows,
    );
    try {
      await octopCronApi.patch(agentId, job.id, { enabled });
    } catch (e) {
      setError(apiErrorMessage(e, t("cronJobs.operationFailed"), t));
    } finally {
      setChanging(null);
      retry();
    }
  };
  const remove = async (job: UpcomingJob) => {
    setChanging(job.id);
    setError("");
    try {
      await octopCronApi.delete(agentId, job.id);
      setJobs((rows) => rows?.filter((row) => row.id !== job.id) ?? rows);
    } catch (e) {
      setError(apiErrorMessage(e, t("cronJobs.operationFailed"), t));
    } finally {
      setChanging(null);
    }
  };
  if (!jobs && !error) return <Spin size="small" className={styles.spin} />;
  const shown = all ? jobs ?? [] : (jobs ?? []).slice(0, FIRST);
  return (
    <>
      <div className={styles.headingRow}>
        <h5 className={styles.heading}>{t("botProfile.upcoming")}</h5>
        <Button
          size="small"
          type="text"
          icon={<RefreshCw size={13} />}
          aria-label={t("common.refresh")}
          title={t("common.refresh")}
          onClick={retry}
        />
      </div>
      {error && (
        <p className={styles.error} role="alert">
          {error}
          {jobs === null && (
            <Button size="small" onClick={retry}>
              {t("common.retry")}
            </Button>
          )}
        </p>
      )}
      {jobs?.length === 0 ? (
        <p className={styles.empty}>{t("botProfile.noUpcoming")}</p>
      ) : (
        jobs && (
          <ul className={styles.card}>
            {shown.map((job) => (
              <li key={job.id} className={styles.job}>
                <Clock size={16} className={styles.glyph} />
                <span className={styles.text}>
                  <strong>{job.name}</strong>
                  <small>{job.schedule}</small>
                </span>
                <Switch
                  size="small"
                  checked={job.enabled}
                  loading={changing === job.id}
                  disabled={
                    !canToggle ||
                    !job.can_toggle ||
                    (changing !== null && changing !== job.id)
                  }
                  aria-label={t("botProfile.toggle", { name: job.name })}
                  onChange={(on) => void toggle(job, on)}
                />
                {canToggle && (
                  <Popconfirm
                    title={t("cronJobs.deleteConfirm")}
                    okText={t("common.delete")}
                    cancelText={t("common.cancel")}
                    okButtonProps={{ danger: true }}
                    onConfirm={() => remove(job)}
                  >
                    <Button
                      size="small"
                      type="text"
                      danger
                      icon={<Trash2 size={14} />}
                      disabled={changing !== null}
                      aria-label={t("botProfile.delete", { name: job.name })}
                      title={t("common.delete")}
                    />
                  </Popconfirm>
                )}
              </li>
            ))}
            {!all && jobs.length > FIRST && (
              <li>
                <button
                  type="button"
                  className={styles.more}
                  onClick={() => setAll(true)}
                >
                  {t("botProfile.showMore")}
                </button>
              </li>
            )}
          </ul>
        )
      )}
    </>
  );
}

function Library({ agentId }: { agentId: string }) {
  const { t } = useTranslation();
  const {
    rows: files,
    error,
    setError,
    retry,
  } = useProfileList(agentId, loadFiles, "octopBot.failed");
  const [filter, setFilter] = useState("");
  const [downloading, setDownloading] = useState<string | null>(null);
  const open = async (file: LibraryFile) => {
    if (downloading) return;
    setDownloading(file.path);
    setError("");
    try {
      await saveBlobAsFile(
        await botProfileApi.download(agentId, file.path),
        file.name,
      );
    } catch (e) {
      setError(apiErrorMessage(e, t("octopBot.failed"), t));
    } finally {
      setDownloading(null);
    }
  };
  const visibleFiles = useMemo(() => {
    const query = filter.trim().toLowerCase();
    if (!query || !files) return files ?? [];
    return files.filter((file) => file.name.toLowerCase().includes(query));
  }, [files, filter]);
  if (!files && !error) return <Spin size="small" className={styles.spin} />;
  return (
    <>
      {error && (
        <p className={styles.error} role="alert">
          {error}
          {files === null && (
            <Button size="small" onClick={retry}>
              {t("common.retry")}
            </Button>
          )}
        </p>
      )}
      {files && files.length > 0 && (
        <div className={styles.toolbar}>
          {files.length > 4 && (
            <Input
              size="small"
              allowClear
              prefix={<Search size={13} />}
              placeholder={t("botProfile.searchFiles")}
              aria-label={t("botProfile.searchFiles")}
              value={filter}
              onChange={(e) => setFilter(e.target.value)}
            />
          )}
          <Button
            size="small"
            type="text"
            icon={<RefreshCw size={13} />}
            aria-label={t("common.refresh")}
            title={t("common.refresh")}
            onClick={retry}
          />
        </div>
      )}
      {files?.length === 0 && (
        <p className={styles.empty}>{t("botProfile.noFiles")}</p>
      )}
      {filter.trim() && files && files.length > 0 && !visibleFiles.length && (
        <p className={styles.empty}>{t("botProfile.noMatchingFiles")}</p>
      )}
      {PERIODS.map((period) => {
        const group = visibleFiles.filter((file) => file.period === period);
        if (!group.length) return null;
        return (
          <section key={period} aria-label={t("botProfile." + period)}>
            <h5 className={styles.heading}>{t("botProfile." + period)}</h5>
            <ul className={styles.files}>
              {group.map((file) => {
                const Icon = fileIcon(file);
                const busy = downloading === file.path;
                return (
                  <li key={file.path}>
                    <button
                      type="button"
                      className={styles.file}
                      title={file.path}
                      disabled={downloading !== null}
                      aria-busy={busy || undefined}
                      aria-label={t("botProfile.download", { name: file.name })}
                      onClick={() => void open(file)}
                    >
                      <Icon size={16} className={styles.glyph} />
                      <span>{file.name}</span>
                      {busy && <Spin size="small" />}
                    </button>
                  </li>
                );
              })}
            </ul>
          </section>
        );
      })}
    </>
  );
}

/** Grok-style Bot profile body: upcoming scheduled tasks and the files it made. */
export default function BotActivityLibrary({
  agentId,
  canToggle,
}: {
  agentId: string;
  canToggle: boolean;
}) {
  const { t } = useTranslation();
  const [tab, setTab] = useState<"activity" | "library">("activity");
  // A stock Octop server (theme build) does not track the files a Bot made.
  if (isOctopTheme())
    return (
      <div className={styles.root}>
        <Upcoming key={agentId} agentId={agentId} canToggle={canToggle} />
      </div>
    );
  return (
    <div className={styles.root}>
      <Segmented
        block
        value={tab}
        onChange={(value) => setTab(value as "activity" | "library")}
        options={[
          { value: "activity", label: t("botProfile.activity") },
          { value: "library", label: t("botProfile.library") },
        ]}
      />
      {tab === "activity" ? (
        <Upcoming key={agentId} agentId={agentId} canToggle={canToggle} />
      ) : (
        <Library key={agentId} agentId={agentId} />
      )}
    </div>
  );
}
