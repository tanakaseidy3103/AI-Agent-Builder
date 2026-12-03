/** One execution with its node-level results. Everything shown comes from the stored execution; nothing is inferred. */
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, parseTime } from "../api";
import { Button, ErrorNote, Pill, sectionTitle, type Tone } from "../workspace/kit";
import { Retry } from "../workspace/icons";
import { useW, type WKey } from "./i18n";
import { TERMINAL, type Execution, type ExecStatus, type NodeRun } from "./types";

export const execTone = (s: string): Tone =>
  s === "completed" ? "ok" : s === "failed" ? "bad" : s === "cancelled" || s === "skipped" ? "mute" : "info";

export function ExecPill({ status }: { status: ExecStatus | NodeRun["status"] }) {
  const w = useW();
  return <Pill tone={execTone(status)}>{w(`st.${status}` as WKey)}</Pill>;
}

/** Polls while the execution is queued or running, then stops. */
export function useExecution(id: string | null | undefined) {
  return useQuery({
    queryKey: ["execution", id], enabled: !!id,
    queryFn: () => api<Execution>(`/studio/executions/${id}`),
    refetchInterval: (q) => (q.state.data && TERMINAL.includes(q.state.data.status) ? false : 700),
  });
}

const json = (v: unknown) => JSON.stringify(v, null, 2);

function Block({ label, value, tone }: { label: string; value: unknown; tone?: "bad" }) {
  return (
    <div className="min-w-0">
      <p className={`${sectionTitle} mb-1`}>{label}</p>
      <pre className={`max-h-48 overflow-auto rounded border px-2 py-1.5 font-mono text-[11.5px] leading-snug whitespace-pre-wrap break-words ${tone === "bad" ? "border-bad/30 bg-bad/5 text-bad" : "border-line bg-canvas text-ink"}`}>
        {typeof value === "string" ? value : json(value)}
      </pre>
    </div>
  );
}

export function NodeRuns({ nodes }: { nodes: NodeRun[] }) {
  const w = useW();
  return (
    <ol className="space-y-2" aria-label={w("ex.nodes")}>
      {nodes.map((n) => (
        <li key={n.node_id} data-testid={`run-${n.node_id}`} data-status={n.status} className="rounded-md border border-line bg-panel">
          <details open={n.status === "failed"}>
            <summary className="flex cursor-pointer flex-wrap items-center gap-2 px-3 py-2 text-[13px]">
              <ExecPill status={n.status} />
              <span className="font-mono text-ink">{n.node_id}</span>
              <span className="text-faint">{n.type}</span>
              {n.mocked && <Pill tone="warn" title={w("test.mockedNote")}>{w("test.mocked")}</Pill>}
              {typeof n.detail?.skill === "string" && <span className="font-mono text-[11.5px] text-mute">{n.detail.skill}</span>}
              {typeof n.detail?.model === "string" && <span className="font-mono text-[11.5px] text-mute">{n.detail.model}</span>}
              {n.status !== "skipped" && <span className="ml-auto text-[11.5px] text-mute">{w("test.duration", { ms: n.duration_ms })}</span>}
            </summary>
            <div className="grid gap-2 border-t border-line px-3 py-2 sm:grid-cols-2">
              {n.status === "skipped" ? <p className="text-[12px] text-mute">{w("test.skipped")}</p> : (
                <>
                  <Block label={w("test.nodeInput")} value={n.input} />
                  {n.error ? <Block label={w("test.nodeError")} value={n.error} tone="bad" /> : <Block label={w("test.nodeOutput")} value={n.output} />}
                  {n.mocked && <p className="text-[11.5px] text-warn sm:col-span-2">{w("test.mockedNote")}</p>}
                </>
              )}
            </div>
          </details>
        </li>
      ))}
    </ol>
  );
}

export function ExecutionView({ ex, onOpenWorkflow }: { ex: Execution; onOpenWorkflow?: () => void }) {
  const w = useW();
  const qc = useQueryClient();
  const refresh = () => ["execution", "executions", "workflow", "workflows", "workflow-stats"].forEach((k) => qc.invalidateQueries({ queryKey: [k] }));
  const cancel = useMutation({ mutationFn: () => api<Execution>(`/studio/executions/${ex.id}/cancel`, { method: "POST" }), onSuccess: refresh });
  const retry = useMutation({ mutationFn: () => api<Execution>(`/studio/executions/${ex.id}/retry`, { method: "POST" }), onSuccess: refresh });
  const live = !TERMINAL.includes(ex.status);
  return (
    <section className="space-y-3" aria-label={w("test.result")} data-testid="execution" data-status={ex.status}>
      <div className="flex flex-wrap items-center gap-2 text-[13px]">
        <ExecPill status={ex.status} />
        <Pill tone={ex.mode === "run" ? "accent" : "mute"}>{w(ex.mode === "run" ? "ex.mode.run" : "ex.mode.test")}</Pill>
        {ex.workflow_name && <span className="font-medium text-ink">{ex.workflow_name} · v{ex.version}</span>}
        {ex.duration_ms != null && <span className="text-mute">{w("test.duration", { ms: ex.duration_ms })}</span>}
        <span className="text-faint">{new Date(parseTime(ex.created_at)).toLocaleString()}</span>
        {ex.retry_of && <span className="text-[11.5px] text-mute">{w("ex.retryOf", { id: ex.retry_of.slice(0, 8) })}</span>}
        <span className="ml-auto flex gap-1.5">
          {onOpenWorkflow && <Button size="sm" variant="quiet" onClick={onOpenWorkflow}>{w("ex.openWorkflow")}</Button>}
          {live && !ex.cancel_requested && <Button size="sm" onClick={() => cancel.mutate()} disabled={cancel.isPending}>{w("ex.cancel")}</Button>}
          {(ex.status === "failed" || ex.status === "cancelled") && <Button size="sm" onClick={() => retry.mutate()} disabled={retry.isPending}><Retry size={13} />{w("ex.retry")}</Button>}
        </span>
      </div>
      {ex.cancel_requested && live && <p className="text-[12px] text-warn" role="status">{w("ex.cancelRequested")}</p>}
      {cancel.error && <ErrorNote error={cancel.error} />}
      {retry.error && <ErrorNote error={retry.error} />}
      {ex.error && <Block label={w("ex.error")} value={ex.error} tone="bad" />}
      {ex.status === "completed" && <Block label={w("ex.output")} value={ex.output} />}
      {ex.nodes && <NodeRuns nodes={ex.nodes} />}
      {!!ex.notifications?.length && (
        <div>
          <p className={`${sectionTitle} mb-1`}>{w("ex.notifications")}</p>
          <ul className="space-y-1 text-[12.5px]">{ex.notifications.map((n) => <li key={n.id}><span className="font-medium">{n.recipient}</span>: {n.message}</li>)}</ul>
        </div>
      )}
    </section>
  );
}
