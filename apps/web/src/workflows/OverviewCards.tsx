/** Dashboard block: workflow and execution counts plus the latest runs, straight from /studio/workflow-stats and
 * /studio/executions. Shows nothing invented: zero is zero. */
import { useQuery } from "@tanstack/react-query";
import { api, parseTime } from "../api";
import { href } from "../route";
import { ErrorNote, card, sectionTitle } from "../workspace/kit";
import { ExecPill } from "./ExecutionView";
import { useW } from "./i18n";
import type { Execution, WfStats } from "./types";

export function WorkflowSummary() {
  const w = useW();
  const stats = useQuery({ queryKey: ["workflow-stats"], queryFn: () => api<WfStats>("/studio/workflow-stats") });
  const runs = useQuery({ queryKey: ["executions", "recent"], queryFn: () => api<Execution[]>("/studio/executions?limit=5") });
  // tolerate an unexpected shape (e.g. an older API without this route): this card must never take the dashboard down
  const s = stats.data && typeof stats.data === "object" && !Array.isArray(stats.data) ? stats.data : undefined;
  const recent = Array.isArray(runs.data) ? runs.data : undefined;
  return (
    <section aria-label={w("dash.workflows")} className="grid gap-3 lg:grid-cols-[minmax(0,1fr)_minmax(0,1.4fr)]" data-testid="wf-summary">
      {(stats.error || runs.error) && <ErrorNote error={stats.error ?? runs.error} />}
      <div className={`${card} flex flex-wrap gap-x-8 gap-y-2 px-4 py-3`}>
        <a href={href("workflows")} className="flex items-baseline gap-2 hover:underline">
          <span className="text-xl font-semibold tabular-nums text-ink">{s?.workflows ?? "—"}</span>
          <span className="text-[12.5px] text-mute">{w("dash.workflows")}{s ? ` · ${w("dash.wfValid", { v: s.valid, a: s.approved })}` : ""}</span>
        </a>
        <a href={href("executions")} className="flex items-baseline gap-2 hover:underline">
          <span className="text-xl font-semibold tabular-nums text-ink">{s?.executions_total ?? "—"}</span>
          <span className="text-[12.5px] text-mute">{w("dash.runs")}</span>
          {!!s?.executions?.failed && <span className="text-[12.5px] font-medium text-bad">{w("dash.failedRuns", { n: s.executions.failed })}</span>}
        </a>
      </div>
      <div className={`${card} px-4 py-3`}>
        <h2 className={`${sectionTitle} mb-2`}>{w("dash.recentRuns")}</h2>
        {recent?.length === 0 && <p className="text-[12.5px] text-mute">{w("ex.emptyBody")}</p>}
        <ul className="space-y-1">
          {recent?.map((e) => (
            <li key={e.id}>
              <a href={href("executions", e.id)} className="flex flex-wrap items-center gap-2 text-[12.5px] hover:underline">
                <ExecPill status={e.status} /><span className="text-ink">{e.workflow_name} · v{e.version}</span>
                <span className="text-mute">{w(e.mode === "run" ? "ex.mode.run" : "ex.mode.test")}</span>
                <span className="ml-auto text-faint">{new Date(parseTime(e.created_at)).toLocaleString()}</span>
              </a>
            </li>
          ))}
        </ul>
      </div>
    </section>
  );
}
