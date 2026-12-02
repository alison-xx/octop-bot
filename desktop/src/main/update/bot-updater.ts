import type { SelectedRelease } from "./update-coordinator";

export const FIRST_CHECK_DELAY_MS = 30_000;
export const CHECK_INTERVAL_MS = 6 * 60 * 60 * 1000;

export type BotUpdateState =
  | { kind: "idle" }
  | { kind: "checking" }
  | { kind: "available"; release: SelectedRelease }
  | { kind: "downloading"; release: SelectedRelease; received: number; total: number; verifying?: boolean }
  | { kind: "ready"; release: SelectedRelease; path: string }
  | { kind: "error"; message: string; release?: SelectedRelease };

export interface BotUpdaterDeps {
  /** The newest installable release for this install, or `null` when current. */
  select(): Promise<SelectedRelease | null>;
  /** Download the release's package to a staging file; resolves to its path. */
  download(release: SelectedRelease, progress: (received: number, total: number) => void): Promise<string>;
  /** Integrity check of a downloaded package against the manifest digest. */
  verify(release: SelectedRelease, path: string): Promise<boolean>;
  /** Tell the user a release is ready (once per version). */
  notifyReady(release: SelectedRelease): void;
  notifyAvailable(release: SelectedRelease): void;
  /** Rebuild menus that show the update state. */
  onChange(state: BotUpdateState): void;
  log(message: string): void;
  setTimer(run: () => void, ms: number): unknown;
  clearTimer(handle: unknown): void;
}

export class BotUpdater {
  private state: BotUpdateState = { kind: "idle" };
  private timer: unknown = null;
  private running: Promise<BotUpdateState> | null = null;
  private notified = new Set<string>();
  private readonly deps: BotUpdaterDeps;

  constructor(deps: BotUpdaterDeps) {
    this.deps = deps;
  }

  get current(): BotUpdateState {
    return this.state;
  }

  invalidatePackage(message: string): void {
    if (this.state.kind === "ready") this.set({ kind: "error", release: this.state.release, message });
  }

  /** Start the schedule: first check soon after launch, then every few hours. */
  start(): void {
    this.schedule(FIRST_CHECK_DELAY_MS);
  }

  stop(): void {
    if (this.timer !== null) this.deps.clearTimer(this.timer);
    this.timer = null;
  }

  private schedule(ms: number): void {
    this.stop();
    this.timer = this.deps.setTimer(() => {
      void this.check().finally(() => this.schedule(CHECK_INTERVAL_MS));
    }, ms);
  }

  private set(state: BotUpdateState): void {
    this.state = state;
    this.deps.onChange(state);
  }

  /**
   * Discover a release without starting its download. Concurrent calls share
   * one run; a release that is already downloaded and verified is kept.
   */
  check(): Promise<BotUpdateState> {
    this.running ??= this.run().finally(() => {
      this.running = null;
    });
    return this.running;
  }

  private async run(): Promise<BotUpdateState> {
    const before = this.state;
    if (before.kind === "idle" || (before.kind === "error" && !before.release)) this.set({ kind: "checking" });
    let release: SelectedRelease | null;
    try {
      release = await this.deps.select();
    } catch (err) {
      this.deps.log(`update check failed: ${String(err)}`);
      // A failed check keeps a package that is already waiting.
      this.set(before.kind === "ready" ? before : { kind: "error", message: messageOf(err) });
      return this.state;
    }
    if (!release) {
      this.set({ kind: "idle" });
      return this.state;
    }
    if (before.kind === "ready" && before.release.tag === release.tag && before.release.asset.sha256 === release.asset.sha256) {
      this.set(before);
      return this.state;
    }
    this.set({ kind: "available", release });
    if (!this.notified.has(release.tag)) {
      this.notified.add(release.tag);
      this.deps.notifyAvailable(release);
    }
    return this.state;
  }

  /** Confirm only the offer the user saw. Simultaneous checks share the transfer. */
  async confirm(version: string): Promise<BotUpdateState> {
    if (this.running) await this.running;
    const state = this.state;
    if ((state.kind !== "available" && state.kind !== "error") || state.release?.tag !== version) {
      return state;
    }
    this.running = this.transfer(state.release).finally(() => { this.running = null; });
    return this.running;
  }

  private async transfer(release: SelectedRelease): Promise<BotUpdateState> {
    this.set({ kind: "downloading", release, received: 0, total: release.asset.size || 0 });
    try {
      let last = 0;
      let bytes = 0;
      const path = await this.deps.download(release, (received, length) => {
        bytes = received;
        const total = length || release.asset.size || 0;
        const now = Date.now();
        if (now - last < 150 && received !== total) return;
        last = now;
        this.set({ kind: "downloading", release, received, total });
      });
      this.set({ kind: "downloading", release, received: bytes, total: bytes, verifying: true });
      if (!(await this.deps.verify(release, path))) throw new Error("package checksum does not match the manifest");
      this.set({ kind: "ready", release, path });
    } catch (err) {
      this.deps.log(`update download failed: ${String(err)}`);
      this.set({ kind: "error", release, message: messageOf(err) });
      return this.state;
    }
    this.deps.notifyReady(release);
    return this.state;
  }
}

function messageOf(err: unknown): string {
  return err instanceof Error ? err.message : String(err);
}
