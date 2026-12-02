import { useEffect, useRef, useState } from "react";
import { createRoot } from "react-dom/client";
import type { UpdateBridge } from "../../preload/update";
import type { BotUpdateStatus } from "../../shared/ipc-contract";
import mascot from "../../../../dashboard/src/assets/avatars/octop-mascot.webp";
import "./update.css";

declare global {
  interface Window { octopUpdate: UpdateBridge }
}

const params = new URLSearchParams(location.search);
const zh = params.get("locale")?.startsWith("zh") ?? true;
const mac = params.get("platform") === "darwin";
const t = (cn: string, en: string) => zh ? cn : en;
document.documentElement.lang = zh ? "zh-CN" : "en";
const mb = (bytes: number) => (bytes / 1_000_000).toFixed(1);

function ReleaseNotes({ notes }: { notes: string }) {
  const [expanded, setExpanded] = useState(false);
  const scroll = useRef<HTMLDivElement>(null);
  const rows = notes.split(/\r?\n/).map(line => line.trim()).filter(Boolean).map(line => ({
    heading: /^#{1,6}\s/.test(line),
    bullet: /^[-*+]\s/.test(line),
    text: line.replace(/^(?:#{1,6}|[-*+])\s+/, "").replace(/\*\*|`/g, ""),
  }));
  let section = "";
  const bullets: { text: string; section: string }[] = [];
  for (const row of rows) {
    if (row.heading) section = row.text;
    if (row.bullet) bullets.push({ text: row.text, section });
  }
  const groups = new Set<string>();
  const items = bullets.filter(row => {
    if (!row.section || groups.has(row.section)) return false;
    groups.add(row.section);
    return true;
  });
  const source = items.length ? items : bullets.length ? bullets : rows.filter(row => !row.heading).map(row => ({ text: row.text, section: "" }));
  const highlights = source.slice(0, 3).map(row => ({
    ...row, text: row.text.match(/^.*?(?:[。！？]|[.!?](?=\s|$))/u)?.[0] || row.text,
  }));
  const hasMore = rows.length > highlights.length || highlights.some((row, i) => row.text !== source[i]?.text);
  return <section className="notes">
    <div className="section-head"><h2>{t("更新摘要", "What’s new")}</h2>
      {hasMore && <button className="more" aria-controls="release-notes" aria-expanded={expanded} onClick={() => {
        setExpanded(!expanded);
        scroll.current?.scrollTo(0, 0);
      }}>{expanded ? t("收起说明", "Show less") : t("完整说明", "Full notes")}<i aria-hidden="true" /></button>}
    </div>
    <div className="notes-scroll" id="release-notes" ref={scroll} tabIndex={0}>
      {expanded ? rows.map((row, i) => row.heading ? <h3 key={i}>{row.text}</h3> : <p key={i}>{row.text}</p>) :
        highlights.length ? <ul>{highlights.map((row, i) => <li key={i}>{row.section && <strong>{row.section}</strong>}{row.text}</li>)}</ul> :
        <p>{t("此版本未提供更新说明。", "No release notes were provided.")}</p>}
    </div>
  </section>;
}

function Transfer({ progress }: { progress: BotUpdateStatus["progress"] }) {
  const received = progress?.received ?? 0;
  const total = progress?.total ?? 0;
  const verifying = progress?.verifying;
  const latest = useRef(received);
  const [speed, setSpeed] = useState(0);
  useEffect(() => { latest.current = received; }, [received]);
  useEffect(() => {
    let previous = latest.current;
    let time = performance.now();
    const timer = window.setInterval(() => {
      const now = performance.now();
      const rate = (latest.current - previous) * 1000 / (now - time);
      setSpeed(old => rate <= 0 ? 0 : old ? (old + rate) / 2 : rate);
      previous = latest.current;
      time = now;
    }, 1500);
    return () => window.clearInterval(timer);
  }, []);
  const percent = total > 0 ? Math.min(100, Math.floor(100 * received / total)) : undefined;
  const seconds = speed > 0 ? Math.ceil((total - received) / speed) : 0;
  const eta = seconds >= 60 ? t(`约 ${Math.ceil(seconds / 60)} 分钟`, `~${Math.ceil(seconds / 60)} min`) : t(`约 ${seconds} 秒`, `~${seconds} sec`);
  const rate = speed >= 1_000_000 ? mb(speed) + " MB/s" : Math.ceil(speed / 1000) + " KB/s";
  return <div className="transfer">
    <div className="transfer-head"><span role="status">{verifying ? t("正在校验安装包", "Verifying package") : t("正在下载", "Downloading")}</span>
      {percent !== undefined && <b>{percent}<small>%</small></b>}</div>
    <progress aria-label={t("下载进度", "Download progress")} max={100} value={percent}/>
    <div className="bytes"><span>{mb(received)} MB{total > 0 && ` / ${mb(total)} MB`}</span>
      {!verifying && speed > 0 && <span>{rate}{seconds > 0 && ` · ${eta}`}</span>}</div>
  </div>;
}

function UpdateDialog() {
  const [state, setState] = useState<BotUpdateStatus | null>(null);
  const [busy, setBusy] = useState(false);
  const [installError, setInstallError] = useState("");
  useEffect(() => {
    let changed = false;
    const off = window.octopUpdate.onChange(next => { changed = true; setState(next); });
    void window.octopUpdate.state().then(next => { if (!changed) setState(next); });
    return off;
  }, []);
  if (!state) return null;
  const { kind, currentVersion, version, notes, progress } = state;
  const ready = kind === "ready";
  const loading = kind === "downloading";
  const title = ready ? t("更新已就绪", "Your update is ready") : loading ? t("正在准备更新", "Preparing your update") :
    kind === "error" ? t("更新未完成", "Update interrupted") : kind === "idle" ? t("已是最新版本", "You’re up to date") :
    kind === "checking" ? t("正在检查更新", "Checking for updates") : t("发现新版本", "An update is available");
  const installing = busy && ready;
  const action = installing ? t("正在准备安装…", "Preparing installer…") : ready ?
    (mac ? t("打开安装包", "Open installer") : t("重启并更新", "Restart and update")) :
    kind === "error" ? t("重新下载", "Retry download") : t("确认下载", "Download update");
  async function act() {
    if (!version || busy) return;
    setInstallError("");
    setBusy(true);
    try {
      if (ready) setInstallError(await window.octopUpdate.install(version) || "");
      else await window.octopUpdate.confirm(version);
    } catch {
      setInstallError(t("更新操作未完成，请重试。", "The update could not finish. Please try again."));
    } finally { setBusy(false); }
  }
  return <div className="dialog">
    <header className="hero">
      <div className="hero-copy"><span className="brand">Octop Bot</span><h1>{title}</h1>
        <div className="versions"><span>{currentVersion}</span>{version && <><span aria-hidden="true">→</span><b>{version}</b></>}</div>
      </div>
      <div className="art" aria-hidden="true"><img src={mascot} alt="" /></div>
    </header>
    {state.urgent && <p className="urgent">{t("当前版本已低于最低支持版本，建议尽快更新。", "Your version is no longer supported. Please update soon.")}</p>}
    <ReleaseNotes key={version} notes={notes || ""}/>
    <footer>
      {loading && <Transfer progress={progress}/>}
      {ready && !installError && <p className="verified" role="status"><i aria-hidden="true">✓</i>{mac ?
        t("安装包已校验。打开后，将 Octop Bot 拖入「应用程序」。", "Package verified. Open it and drag Octop Bot into Applications.") :
        t("安装包已校验，重启 Octop Bot 即可完成更新。", "Package verified. Restart Octop Bot to install the update.")}</p>}
      {(state.error || installError) && <p className="error" role="alert">{installError || state.error}</p>}
      <div className="actions">
        <button className="secondary" onClick={() => window.close()}>{loading ? t("后台继续", "Continue in background") : ready || kind === "available" ? t("稍后再说", "Later") : t("关闭", "Close")}</button>
        {version && !loading && kind !== "checking" && <button className="primary" disabled={busy} onClick={() => void act()}>{action}</button>}
      </div>
    </footer>
  </div>;
}

createRoot(document.getElementById("root")!).render(<UpdateDialog/>);
