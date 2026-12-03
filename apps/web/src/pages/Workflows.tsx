/** Workflows: list (search, filter, duplicate, delete) and the editor at #/workflows/<id> (or /new, /new/ai, /new/import). */
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { lazy, Suspense, useState } from "react";
import { api, parseTime } from "../api";
import { go, href } from "../route";
import { Button, Empty, ErrorNote, PageHeader, Pill, card, field } from "../workspace/kit";
import { Plus, Spark, Trash } from "../workspace/icons";
import { ExecPill } from "../workflows/ExecutionView";
import { useW } from "../workflows/i18n";
import type { WorkflowRow } from "../workflows/types";

const WorkflowEditor = lazy(() => import("../workflows/WorkflowEditor"));  // React Flow loads only on this page

export function Workflows({ id, tab }: { id?: string; tab?: string }) {
  const w = useW();
  if (id) {
    return (
      <Suspense fallback={<p className="p-6 text-sm text-mute" role="status">…</p>}>
        <WorkflowEditor key={id} id={id === "new" ? null : id} intent={id === "new" ? tab : undefined} />
      </Suspense>
    );
  }
  return <WorkflowList w={w} />;
}

type Filter = "all" | "valid" | "invalid" | "approved";

function WorkflowList({ w }: { w: ReturnType<typeof useW> }) {
  const qc = useQueryClient();
  const list = useQuery({ queryKey: ["workflows"], queryFn: () => api<WorkflowRow[]>("/studio/workflows") });
  const [q, setQ] = useState("");
  const [filter, setFilter] = useState<Filter>("all");
  const [deleting, setDeleting] = useState<WorkflowRow | null>(null);
  const refresh = () => ["workflows", "workflow-stats", "executions"].forEach((k) => qc.invalidateQueries({ queryKey: [k] }));
  const dup = useMutation({ mutationFn: (id: string) => api<{ id: string }>(`/studio/workflows/${id}/duplicate`, { method: "POST" }), onSuccess: refresh });
  const del = useMutation({ mutationFn: (id: string) => api(`/studio/workflows/${id}`, { method: "DELETE" }), onSuccess: () => { setDeleting(null); refresh(); } });
  const rows = (list.data ?? []).filter((r) =>
    (!q.trim() || `${r.name} ${r.description}`.toLowerCase().includes(q.trim().toLowerCase())) &&
    (filter === "all" || (filter === "approved" ? !!r.latest?.approved_at : r.latest?.status === filter)));

  return (
    <div className="h-full overflow-y-auto">
      <div className="mx-auto max-w-5xl space-y-5 px-4 py-6 sm:px-6">
        <PageHeader title={w("wf.title")} body={w("wf.body")}>
          <Button variant="primary" onClick={() => go("workflows", "new")}><Plus size={13} />{w("wf.new")}</Button>
          <Button onClick={() => go("workflows", "new", "ai")}><Spark size={13} />{w("wf.newAi")}</Button>
          <Button onClick={() => go("workflows", "new", "import")}>{w("wf.import")}</Button>
        </PageHeader>
        {list.error && <ErrorNote error={list.error} />}
        {list.data && list.data.length > 0 && (
          <div className="flex flex-wrap items-center gap-2">
            <label htmlFor="wf-search" className="sr-only">{w("wf.search")}</label>
            <input id="wf-search" value={q} onChange={(e) => setQ(e.target.value)} placeholder={w("wf.search")} className={`${field} h-8 w-64 py-1 text-[13px]`} />
            <label htmlFor="wf-filter" className="text-[12.5px] text-mute">{w("wf.filter")}</label>
            <select id="wf-filter" value={filter} onChange={(e) => setFilter(e.target.value as Filter)} className={`${field} h-8 w-40 py-1 text-[13px]`}>
              {(["all", "valid", "invalid", "approved"] as Filter[]).map((f) => <option key={f} value={f}>{w(`wf.filter.${f}`)}</option>)}
            </select>
          </div>
        )}
        {list.isLoading && <p className="text-sm text-mute" role="status">…</p>}
        {list.data?.length === 0 && <Empty title={w("wf.empty")} body={w("wf.emptyBody")} />}
        {list.data && list.data.length > 0 && rows.length === 0 && <p className="text-sm text-mute">{w("wf.noMatch")}</p>}
        <ul className="grid gap-3 sm:grid-cols-2" aria-label={w("wf.title")}>
          {rows.map((r) => (
            <li key={r.id} data-testid={`wf-${r.id}`} className={`${card} flex flex-col gap-2 p-4`}>
              <div className="flex items-start gap-2">
                <a href={href("workflows", r.id)} className="min-w-0 flex-1 truncate text-[14px] font-semibold text-ink hover:underline">{r.name}</a>
                {r.latest && <Pill tone={r.latest.status === "valid" ? "ok" : "bad"}>{w(r.latest.status === "valid" ? "wf.status.valid" : "wf.status.invalid")}</Pill>}
                {r.latest?.approved_at && <Pill tone="ok">{w("wf.approved")}</Pill>}
              </div>
              {r.description && <p className="line-clamp-2 text-[12.5px] text-mute">{r.description}</p>}
              <p className="flex flex-wrap items-center gap-2 text-[12px] text-mute">
                <span>v{r.latest?.version} · {w("wf.versions", { n: r.versions })}</span>
                {r.last_execution ? <span className="flex items-center gap-1">{w("wf.lastRun", { status: "" })}<ExecPill status={r.last_execution.status} /></span> : <span>{w("wf.neverRun")}</span>}
                <span className="text-faint">{new Date(parseTime(r.updated_at)).toLocaleString()}</span>
              </p>
              <div className="mt-auto flex flex-wrap gap-1.5 border-t border-line pt-2">
                <Button size="sm" onClick={() => go("workflows", r.id)}>{w("wf.open")}</Button>
                <Button size="sm" variant="quiet" onClick={() => dup.mutate(r.id)} disabled={dup.isPending}>{w("wf.duplicate")}</Button>
                <Button size="sm" variant="quiet" onClick={() => setDeleting(r)}><Trash size={12} />{w("wf.delete")}</Button>
              </div>
            </li>
          ))}
        </ul>
        {dup.error && <ErrorNote error={dup.error} />}
        {deleting && (
          <div role="alertdialog" aria-labelledby="wf-del" className={`${card} space-y-2 border-bad/40 p-4`}>
            <p id="wf-del" className="text-[13px] text-ink">{w("wf.confirmDelete", { name: deleting.name })}</p>
            <div className="flex gap-2">
              <Button size="sm" variant="primary" onClick={() => del.mutate(deleting.id)} disabled={del.isPending}>{w("wf.delete")}</Button>
              <Button size="sm" variant="quiet" onClick={() => setDeleting(null)}>{w("test.cancel")}</Button>
            </div>
            {del.error && <ErrorNote error={del.error} />}
          </div>
        )}
      </div>
    </div>
  );
}
