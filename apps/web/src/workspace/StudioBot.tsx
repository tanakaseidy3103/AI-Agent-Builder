/** The agent being built, with state derived from the job and stored status. */
import type { Job } from "../api";
import { useT, type Key } from "../i18n";
import { JOURNEY, journey, type BotState, type StepState } from "./agents";
import { Chip } from "./icons";

const STEP: Record<StepState, string> = {
  done: "text-ok", current: "bg-accent/15 font-medium text-accent-ink", failed: "bg-bad/10 font-medium text-bad",
  warn: "bg-warn/10 font-medium text-warn", todo: "text-faint",
};
import { taskOf } from "./Office";

const TONE: Record<BotState, string> = {
  idle: "text-mute", analyzing: "text-accent-ink", planning: "text-accent-ink", generating: "text-accent-ink",
  reviewing: "text-info", testing: "text-info", completed: "text-ok", failed: "text-bad",
};

export function StudioBot({ job, state, versionStatus, awaitingApproval }: { job?: Job; state: BotState; versionStatus?: string; awaitingApproval: boolean }) {
  const t = useT();
  const running = job?.stages.find((s) => s.status === "running");
  const steps = journey(job, versionStatus, awaitingApproval);
  // finished but tests/evals failed: not a success, so never shown in the success colour
  const unverified = state === "completed" && versionStatus !== "verified";
  const tone = unverified ? "text-warn" : TONE[state];
  const next: Key = awaitingApproval ? "bot.next.approve"
    : state === "idle" ? (job ? "bot.next.queued" : "bot.next.describe")
    : state === "failed" ? (job?.status === "failed" ? "bot.next.retry" : "bot.next.fix")
    : state === "completed" ? (versionStatus === "verified" ? "bot.next.export" : "bot.next.review")
    : "bot.next.wait";
  return (
    <section aria-label={t("bot.title")} data-testid="studio-bot" data-state={state} data-verified={state === "completed" ? !unverified : undefined}
      className="space-y-3 border-b border-line bg-canvas px-4 py-4 sm:px-6">
      <div className="flex items-center gap-3">
        <span aria-hidden="true" data-bot={state} className={`grid h-10 w-10 shrink-0 place-items-center rounded-lg border border-line bg-panel ${tone}`}><Chip size={20} /></span>
        <div className="min-w-0 flex-1" aria-live="polite">
          <p className={`text-sm font-semibold ${tone}`}>{unverified ? t("bot.unverified") : t(`bot.${state}` as Key)}</p>
          {running && <p className="truncate text-[12.5px] text-ink/90">{taskOf(t, running.name, running.detail)}{running.detail ? ` (${running.detail})` : ""}</p>}
          <p className="text-[12px] text-mute">{t(next)}</p>
        </div>
      </div>
      <ol aria-label={t("journey.title")} className="flex flex-wrap items-center gap-x-1 gap-y-1 text-[12px]" data-testid="journey">
        {JOURNEY.map((k, i) => {
          const s = steps[i];
          return (
            <li key={k} data-step={k} data-state={s} aria-current={s === "current" ? "step" : undefined} className="flex items-center gap-1">
              <span className={`inline-flex items-center gap-1 rounded px-1.5 py-0.5 ${STEP[s]}`}>
                <span aria-hidden="true">{s === "done" ? "✓" : s === "failed" ? "✗" : s === "warn" ? "!" : `${i + 1}`}</span>
                {t(`journey.${k}` as Key)}<span className="sr-only"> ({t(`journey.state.${s}` as Key)})</span>
              </span>
              {i < JOURNEY.length - 1 && <span aria-hidden="true" className="text-faint">›</span>}
            </li>
          );
        })}
      </ol>
    </section>
  );
}
