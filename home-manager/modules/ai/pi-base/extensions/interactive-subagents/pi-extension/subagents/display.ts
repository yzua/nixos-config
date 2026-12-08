// Widget and status-notification timers for running Subagent runs.
import type { ExtensionAPI, ExtensionContext } from "@mariozechner/pi-coding-agent";
import type { RunningSubagent } from "./managed-run.ts";
import { renderSubagentWidgetLines } from "./presentation.ts";
import type { RunStatusMonitor, StatusConfig } from "./status.ts";

// Timers are also published on process-global slots: /reload re-imports the
// extension with fresh state while the old module's timers keep running, so
// the new module clears them at load. See
// https://github.com/HazAT/pi-interactive-subagents/issues/5
export const WIDGET_INTERVAL_KEY = Symbol.for("pi-subagents/widget-interval");
export const STATUS_INTERVAL_KEY = Symbol.for("pi-subagents/status-interval");

/** Clear timers left by a previous load of this extension. */
export function clearReloadedTimers(): void {
  for (const key of [WIDGET_INTERVAL_KEY, STATUS_INTERVAL_KEY]) {
    const previous = (globalThis as any)[key];
    if (previous) {
      clearInterval(previous);
      (globalThis as any)[key] = null;
    }
  }
}

export class RunDisplay {
  /** Latest context from session_start, used for widget updates. */
  private ctx: ExtensionContext | null = null;
  private pi: Pick<ExtensionAPI, "sendMessage"> | null = null;
  private widgetInterval: ReturnType<typeof setInterval> | null = null;
  private statusInterval: ReturnType<typeof setInterval> | null = null;

  constructor(
    private readonly running: Map<string, RunningSubagent>,
    private readonly monitor: RunStatusMonitor,
    private readonly config: StatusConfig,
  ) {}

  attach(pi: Pick<ExtensionAPI, "sendMessage">): void {
    this.pi = pi;
  }

  attachContext(ctx: ExtensionContext): void {
    this.ctx = ctx;
  }

  /** A run started (keep timers going) or the run set changed (re-render). */
  refresh(started: boolean): void {
    if (!started) {
      this.update();
      return;
    }
    this.startWidgetRefresh();
    if (this.pi) this.startStatusRefresh(this.pi);
  }

  update(): void {
    const ctx = this.ctx;
    if (!ctx?.hasUI) return;

    if (this.running.size === 0) {
      ctx.ui.setWidget("subagent-status", undefined);
      this.stopWidget();
      return;
    }

    ctx.ui.setWidget(
      "subagent-status",
      (_tui: any, _theme: any) => ({
        invalidate() {},
        render: (width: number) =>
          renderSubagentWidgetLines(
            Array.from(this.running.values()),
            width,
            (agent) => this.monitor.snapshot(agent, Date.now()),
            this.config.enabled,
          ),
      }),
      { placement: "aboveEditor" },
    );
  }

  dispose(): void {
    this.stopWidget();
    this.stopStatus();
  }

  private stopWidget(): void {
    if (!this.widgetInterval) return;
    clearInterval(this.widgetInterval);
    this.widgetInterval = null;
    (globalThis as any)[WIDGET_INTERVAL_KEY] = null;
  }

  private stopStatus(): void {
    if (!this.statusInterval) return;
    clearInterval(this.statusInterval);
    this.statusInterval = null;
    (globalThis as any)[STATUS_INTERVAL_KEY] = null;
  }

  private startWidgetRefresh(): void {
    if (this.widgetInterval) return;
    this.update(); // immediate first render
    this.widgetInterval = setInterval(() => this.update(), 1000);
    (globalThis as any)[WIDGET_INTERVAL_KEY] = this.widgetInterval;
  }

  private startStatusRefresh(pi: Pick<ExtensionAPI, "sendMessage">): void {
    if (!this.config.enabled || this.statusInterval) return;

    this.statusInterval = setInterval(() => {
      if (this.running.size === 0) {
        this.stopStatus();
        return;
      }

      const { widgetChanged, notification } = this.monitor.refresh(
        this.running.values(),
        Date.now(),
      );
      if (widgetChanged) this.update();

      if (notification) {
        pi.sendMessage(
          {
            customType: "subagent_status",
            content: notification.content,
            display: true,
            details: { lines: notification.lines, overflow: notification.overflow },
          },
          { triggerTurn: true, deliverAs: "steer" },
        );
      }
    }, 1000);

    (globalThis as any)[STATUS_INTERVAL_KEY] = this.statusInterval;
  }
}
