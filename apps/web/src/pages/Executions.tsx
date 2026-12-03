/** Execution history: every stored workflow run, node-level results, cancel/retry, and in-app notifications. */
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { api, parseTime } from "../api";
import { go, href } from "../route";
import { Button, Empty, ErrorNote, PageHeader, card, field, sectionTitle } from "../workspace/kit";
import { ExecPill, ExecutionView, useExecution } from "../workflows/ExecutionView";
import { useW, type WKey } from "../workflows/i18n";
import type { Execution, ExecStatus } from "../workflows/types";

type Note = { id: string; workflow_id: string; execution_id: string; mode: string; recipient: string; message: string; created_at: string; read_at: string | null };

export function Executions({ id }: { id?: string }) {
  const w = useW();
  const qc = useQueryClient();
  const [status, setStatus] = useState<"" | ExecStatus>("");
  const list = useQuery({
    queryKey: ["executions", status], queryFn: () => api<Execution[]>(`/studio/executions${status ? `?status=${status}` : ""}`),
    refetchInterval: (q) => (q.state.data?.some((e) => e.status === "queued" || e.status === "running") ? 1500 : false),
  });
  const notes = useQuery({ queryKey: ["notifications"], queryFn: () => api<Note[]>("/studio/notifications?limit=20") });
  const read = useMutation({ mutationFn: (nid: string) => api(`/studio/notifications/${nid}/read`, { method: "POST" }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["notifications"] }) });
  const current = useExecution(id);

  return (
    <div className="h-full overflow-y-auto">
      <div className="mx-auto grid max-w-6xl gap-5 px-4 py-6 sm:px-6 lg:grid-cols-[minmax(0,1fr)_minmax(0,1.3fr)]">
        <div className="space-y-4">
          <PageHeader title={w("ex.title")} body={w("ex.body")} />
          <div className="flex items-center gap-2">
            <label htmlFor="ex-status" className="text-[12.5px] text-mute">{w("ex.status")}</label>
            <select id="ex-status" value={status} onChange={(e) => setStatus(e.target.value as ExecStatus | "")} className={`${field} h-8 w-40 py-1 text-[13px]`}>
              <option value="">{w("wf.filter.all")}</option>
              {(["queued", "running", "completed", "failed", "cancelled"] as ExecStatus[]).map((s) => <option key={s} value={s}>{w(`st.${s}` as WKey)}</option>)}
            </select>
          </div>
          {list.error && <ErrorNote error={list.error} />}
          {list.data?.length === 0 && <Empty title={w("ex.empty")} body={w("ex.emptyBody")} />}
          <ul className="space-y-1.5" aria-label={w("ex.title")}>
            {list.data?.map((e) => (
              <li key={e.id}>
                <a href={href("executions", e.id)} aria-current={e.id === id ? "true" : undefined} data-testid={`ex-${e.id}`}
                  className={`flex flex-wrap items-center gap-2 rounded-md border px-3 py-2 text-[12.5px] ${e.id === id ? "border-accent/50 bg-accent/5" : "border-line hover:bg-hover/60"}`}>
                  <ExecPill status={e.status} />
                  <span className="font-medium text-ink">{e.workflow_name ?? e.workflow_id} · v{e.version}</span>
                  <span className="text-mute">{w(e.mode === "run" ? "ex.mode.run" : "ex.mode.test")}</span>
                  {e.duration_ms != null && <span className="text-mute">{e.duration_ms} ms</span>}
                  <span className="ml-auto text-faint">{new Date(parseTime(e.created_at)).toLocaleString()}</span>
                  {e.error && <span className="w-full truncate text-bad">{e.error}</span>}
                </a>
              </li>
            ))}
          </ul>
          <section className={`${card} space-y-2 p-3`} aria-label={w("ex.inbox")}>
            <p className={sectionTitle}>{w("ex.inbox")}</p>
            {notes.data?.length === 0 && <p className="text-[12.5px] text-mute">—</p>}
            <ul className="space-y-1.5">
              {notes.data?.map((n) => (
                <li key={n.id} className={`flex flex-wrap items-center gap-2 text-[12.5px] ${n.read_at ? "text-mute" : "text-ink"}`}>
                  <span className="font-medium">{n.recipient}</span><span>{n.message}</span>
                  <span className="text-faint">{n.mode}</span>
                  {!n.read_at && <Button size="sm" variant="quiet" className="ml-auto" onClick={() => read.mutate(n.id)}>{w("ex.markRead")}</Button>}
                </li>
              ))}
            </ul>
          </section>
        </div>
        <div className={`${card} min-h-[240px] p-4`}>
          {!id && <p className="text-[12.5px] text-mute">{w("ex.select")}</p>}
          {current.error && <ErrorNote error={current.error} />}
          {current.data && <ExecutionView ex={current.data} onOpenWorkflow={() => go("workflows", current.data!.workflow_id)} />}
        </div>
      </div>
    </div>
  );
}
