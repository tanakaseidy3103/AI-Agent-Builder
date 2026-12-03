/** Visual workflow editor (React Flow). The canvas edits the same structured definition the API validates and runs.
 * Live validation comes from the server's validator; nothing here decides whether a workflow is valid. */
import { Background, Controls, Handle, Position, ReactFlow, type Connection, type Edge, type EdgeChangeset, type Node,
  type NodeChangeset, type NodeProps } from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useMemo, useRef, useState } from "react";
import { api } from "../api";
import { go, href } from "../route";
import { Button, ErrorNote, Pill, Tabs, field, sectionTitle } from "../workspace/kit";
import { Check, Cross, Download, Plus, Spark } from "../workspace/icons";
import { ExecutionView, ExecPill, useExecution } from "./ExecutionView";
import { connect, connectionProblem, emptyDefinition, newNode, removeNode, renameNode, sameJson, sourceHandles, toHandle, NODE_ID_RE } from "./graph";
import { useW } from "./i18n";
import { NodeConfig } from "./NodeConfig";
import type { Catalog, Definition, Draft, Execution, NodeRun, NodeType, Version, WfReport, WorkflowDetail } from "./types";

type NodeData = { node: Definition["nodes"][number]; issues: number; warns: number; run?: NodeRun };
type Panel = "node" | "validation" | "test" | "versions";

const TYPE_COLOR: Record<NodeType, string> = {
  trigger: "border-l-ok", skill: "border-l-accent", ai: "border-l-accent", transform: "border-l-info", condition: "border-l-warn",
  http: "border-l-info", database: "border-l-info", notify: "border-l-info", output: "border-l-ok",
};

function WfNodeView({ data, selected }: NodeProps<Node<NodeData>>) {
  const n = data.node;
  const handles = sourceHandles(n.type);
  return (
    <div data-testid={`node-${n.id}`} data-run={data.run?.status ?? ""} data-issues={data.issues}
      className={`min-w-[150px] max-w-[210px] rounded-md border border-l-[3px] bg-canvas px-2.5 py-1.5 text-left shadow-sm ${TYPE_COLOR[n.type]} ${selected ? "ring-2 ring-accent/60" : ""} ${data.issues ? "border-bad/60" : "border-line"}`}>
      {n.type !== "trigger" && <Handle type="target" position={Position.Left} className="!h-2.5 !w-2.5 !bg-line-strong" />}
      <p className="text-[10.5px] font-semibold uppercase tracking-wide text-faint">{n.type}</p>
      <p className="truncate text-[12.5px] font-medium text-ink">{n.label || n.id}</p>
      <p className="truncate font-mono text-[10.5px] text-mute">{n.id}</p>
      <div className="mt-0.5 flex flex-wrap gap-1">
        {data.issues > 0 && <span className="text-[10.5px] text-bad">✕ {data.issues}</span>}
        {data.warns > 0 && <span className="text-[10.5px] text-warn">! {data.warns}</span>}
        {data.run && <ExecPill status={data.run.status} />}
        {data.run?.mocked && <Pill tone="warn">MOCKED</Pill>}
      </div>
      {handles.map((h, i) => (
        <Handle key={h} id={h} type="source" position={h === "error" ? Position.Bottom : Position.Right}
          style={h === "error" ? undefined : { top: n.type === "condition" ? `${30 + i * 40}%` : "50%" }}
          className={`!h-2.5 !w-2.5 ${h === "error" ? "!bg-bad" : h === "true" ? "!bg-ok" : h === "false" ? "!bg-warn" : "!bg-accent"}`}
          title={h === "out" ? "next" : h} />
      ))}
    </div>
  );
}
const NODE_TYPES = { wf: WfNodeView };

function download(name: string, doc: unknown) {
  const url = URL.createObjectURL(new Blob([JSON.stringify(doc, null, 2)], { type: "application/json" }));
  const a = Object.assign(document.createElement("a"), { href: url, download: name });
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export default function WorkflowEditor({ id, intent }: { id: string | null; intent?: string }) {
  const w = useW();
  const qc = useQueryClient();
  const [wid, setWid] = useState<string | null>(id);
  const [def, setDef] = useState<Definition>(emptyDefinition);
  const [name, setName] = useState("New workflow");
  const [loaded, setLoaded] = useState<number | null>(null);
  const [dirty, setDirty] = useState(false);
  const [selected, setSelected] = useState<string | null>(null);
  const [origin, setOrigin] = useState<{ source: "manual" | "ai" | "import"; prompt?: string }>({ source: "manual" });
  const [draft, setDraft] = useState<Draft | null>(null);
  const [panel, setPanel] = useState<Panel>("node");
  const [aiOpen, setAiOpen] = useState(intent === "ai");
  const [notice, setNotice] = useState<string | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const [runId, setRunId] = useState<string | null>(null);
  const [report, setReport] = useState<WfReport | null>(null);
  const [validationError, setValidationError] = useState<unknown>(null);
  const [canvasKey, setCanvasKey] = useState(0);  // remounting the canvas re-runs fitView for a newly loaded graph
  const fileRef = useRef<HTMLInputElement>(null);

  const catalog = useQuery({ queryKey: ["wf-catalog"], queryFn: () => api<Catalog>("/studio/workflows/catalog"), staleTime: Infinity });
  const detail = useQuery({ queryKey: ["workflow", wid], queryFn: () => api<WorkflowDetail>(`/studio/workflows/${wid}`), enabled: !!wid });
  const run = useExecution(runId);
  const version = detail.data?.history.find((h) => h.version === loaded) ?? null;

  useEffect(() => {  // first load (and after a save) of a stored workflow
    const v = detail.data?.version;
    if (!v || dirty || loaded !== null) return;
    setDef(v.definition); setName(detail.data!.name); setLoaded(v.version); setCanvasKey((k) => k + 1);
  }, [detail.data?.version?.id]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { if (intent === "import") fileRef.current?.click(); }, [intent]);

  const seq = useRef(0);
  useEffect(() => {  // live validation by the server, debounced; stale answers are dropped
    const n = ++seq.current;
    const t = setTimeout(async () => {
      try {
        const r = await api<WfReport>("/studio/workflows/validate", { method: "POST", body: JSON.stringify({ definition: def }) });
        if (n === seq.current) { setReport(r); setValidationError(null); }
      } catch (e) { if (n === seq.current) setValidationError(e); }
    }, 350);
    return () => clearTimeout(t);
  }, [def]);

  const update = (fn: (d: Definition) => Definition) => { setDef((d) => fn(d)); setDirty(true); setNotice(null); };
  const runNodes = useMemo(() => new Map((run.data?.nodes ?? []).map((n) => [n.node_id, n])), [run.data]);
  const issuesOf = (id: string, s: "fail" | "warn") => report?.checks.filter((c) => c.node === id && c.status === s).length ?? 0;

  const rfNodes: Node<NodeData>[] = useMemo(() => def.nodes.map((n, i) => ({
    id: n.id, type: "wf", position: n.position ?? { x: 60 + i * 220, y: 120 }, selected: n.id === selected,
    data: { node: n, issues: issuesOf(n.id, "fail"), warns: issuesOf(n.id, "warn"), run: runNodes.get(n.id) },
  })), [def, selected, report, runNodes]); // eslint-disable-line react-hooks/exhaustive-deps
  const rfEdges: Edge[] = useMemo(() => def.edges.map((e) => ({
    id: e.id, source: e.source, target: e.target, sourceHandle: e.source_handle ?? "out", label: e.source_handle ?? undefined,
    style: e.source_handle === "error" ? { stroke: "var(--color-bad)", strokeDasharray: "4 3" } : undefined,
  })), [def]);

  const onNodesChange = (changes: NodeChangeset<Node<NodeData>>) => {
    for (const c of changes.toArray()) {
      if (c.type === "select" && c.selected) { setSelected(c.id); setPanel("node"); }
      if (c.type === "position" && c.position) {
        const p = c.position;
        update((d) => ({ ...d, nodes: d.nodes.map((n) => (n.id === c.id ? { ...n, position: { x: Math.round(p.x), y: Math.round(p.y) } } : n)) }));
      }
      if (c.type === "remove") { update((d) => removeNode(d, c.id)); if (selected === c.id) setSelected(null); }
    }
  };
  const onEdgesChange = (changes: EdgeChangeset<Edge>) => {
    const gone = new Set(changes.toArray().filter((c) => c.type === "remove").map((c) => c.id));
    if (gone.size) update((d) => ({ ...d, edges: d.edges.filter((e) => !gone.has(e.id)) }));
  };
  const tryConnect = (source: string, target: string, handle: ReturnType<typeof toHandle>) => {
    const why = connectionProblem(def, source, target, handle);
    setProblem(why);
    if (!why) update((d) => connect(d, source, target, handle));
  };
  const onConnect = (c: Connection) => c.source && c.target && tryConnect(c.source, c.target, toHandle(c.sourceHandle));

  const addNode = (type: NodeType) => {
    const n = newNode(type, def, { x: 80 + (def.nodes.length % 5) * 230, y: 60 + Math.floor(def.nodes.length / 5) * 150 + (def.nodes.length % 2) * 40 });
    update((d) => ({ ...d, nodes: [...d.nodes, n] }));
    setSelected(n.id); setPanel("node");
  };

  const refresh = () => ["workflow", "workflows", "workflow-stats", "executions"].forEach((k) => qc.invalidateQueries({ queryKey: [k] }));
  const save = useMutation({
    mutationFn: async () => {
      const body = { definition: { ...def, format_version: 1 }, source: origin.source, prompt: origin.prompt };
      if (!wid) return api<{ id: string; version: Version }>("/studio/workflows", { method: "POST", body: JSON.stringify({ name: name.trim() || "Untitled workflow", ...body }) });
      if (detail.data && name.trim() && name.trim() !== detail.data.name) await api(`/studio/workflows/${wid}`, { method: "PATCH", body: JSON.stringify({ name: name.trim() }) });
      return { id: wid, version: await api<Version>(`/studio/workflows/${wid}/versions`, { method: "POST", body: JSON.stringify(body) }) };
    },
    onSuccess: (r) => {
      if (!wid) { setWid(r.id); window.history.replaceState(null, "", href("workflows", r.id)); }
      setLoaded(r.version.version); setDirty(false); setOrigin({ source: "manual" }); setDraft(null);
      setNotice(w("ed.saved", { v: r.version.version })); refresh();
    },
  });
  const approve = useMutation({
    mutationFn: () => api<Version>(`/studio/workflows/${wid}/versions/${loaded}/approve`, { method: "POST" }),
    onSuccess: refresh,
  });
  const loadVersion = useMutation({
    mutationFn: (n: number) => api<Version>(`/studio/workflows/${wid}/versions/${n}`),
    onSuccess: (v) => { setDef(v.definition); setLoaded(v.version); setDirty(false); setSelected(null); setRunId(null); setCanvasKey((k) => k + 1); },
  });
  const exportAs = useMutation({
    mutationFn: (fmt: "native" | "n8n") => api<{ document: unknown; warnings: string[] }>(`/studio/workflows/${wid}/versions/${loaded}/export/${fmt}`),
    onSuccess: (r, fmt) => {
      download(`${(name || "workflow").replace(/[^\w-]+/g, "-").toLowerCase()}-v${loaded}${fmt === "n8n" ? "-n8n" : ""}.json`, r.document);
      setNotice(r.warnings.length ? r.warnings.join(" · ") : null);
    },
  });
  const loadDraft = (d: Draft, source: "ai" | "import", prompt?: string) => {
    setDef(d.definition); setName(d.name); setDraft(d); setOrigin({ source, prompt }); setDirty(true);
    setSelected(null); setRunId(null); setReport(d.report); setPanel("validation"); setAiOpen(false); setCanvasKey((k) => k + 1);
  };
  const importFile = useMutation({
    mutationFn: async (file: File) => {
      let doc: unknown;
      try { doc = JSON.parse(await file.text()); } catch (e) { throw new Error(`${file.name}: ${(e as Error).message}`); }
      return api<Draft>("/studio/workflows/import", { method: "POST", body: JSON.stringify({ document: doc }) });
    },
    onSuccess: (d) => loadDraft(d, "import"),
  });

  const sel = def.nodes.find((n) => n.id === selected) ?? null;
  const approved = !!version?.approved_at;
  const busy = save.isPending;

  return (
    <div className="flex h-full min-h-0 flex-col">
      <header className="flex flex-wrap items-center gap-2 border-b border-line bg-panel px-3 py-2">
        <h1 className="sr-only">{w("wf.title")}: {name}</h1>
        <a href={href("workflows")} className="text-[12.5px] text-mute hover:text-ink">← {w("ed.back")}</a>
        <label htmlFor="wf-name" className="sr-only">{w("ed.name")}</label>
        <div className="w-56 max-w-full"><input id="wf-name" value={name} onChange={(e) => { setName(e.target.value); setDirty(true); }}
          className={`${field} h-8 py-1 text-[13px] font-medium`} /></div>
        {loaded !== null ? <Pill tone="mute">v{loaded}</Pill> : <Pill tone="warn">{w("wf.status.unsaved")}</Pill>}
        {report && <span data-testid="wf-status" data-status={report.status}><Pill tone={report.status === "valid" ? "ok" : "bad"}>{w(report.status === "valid" ? "wf.status.valid" : "wf.status.invalid")}</Pill></span>}
        {loaded !== null && !dirty && <Pill tone={approved ? "ok" : "mute"}>{w(approved ? "ed.approvedAt" : "ed.notApproved")}</Pill>}
        {dirty && <span className="text-[11.5px] text-warn">{w("ed.dirty")}</span>}
        <span className="ml-auto flex flex-wrap gap-1.5">
          <Button size="sm" onClick={() => setAiOpen((o) => !o)}><Spark size={13} />{w("ed.generate")}</Button>
          <Button size="sm" onClick={() => fileRef.current?.click()}>{w("wf.import")}</Button>
          <input ref={fileRef} type="file" accept="application/json,.json" className="sr-only" aria-label={w("imp.pick")} tabIndex={-1}
            onChange={(e) => { const f = e.target.files?.[0]; if (f) importFile.mutate(f); e.target.value = ""; }} />
          {wid && loaded !== null && !dirty && <>
            <Button size="sm" onClick={() => exportAs.mutate("native")}><Download size={13} />{w("ed.exportNative")}</Button>
            <Button size="sm" onClick={() => exportAs.mutate("n8n")}><Download size={13} />{w("ed.exportN8n")}</Button>
            {!approved && version?.status === "valid" && <Button size="sm" onClick={() => approve.mutate()} disabled={approve.isPending}><Check size={13} />{w("ed.approve")}</Button>}
          </>}
          <Button size="sm" variant="primary" onClick={() => save.mutate()} disabled={busy || (!dirty && loaded !== null)}>{busy ? w("ed.saving") : w("ed.save")}</Button>
        </span>
      </header>
      {(notice || save.error || approve.error || importFile.error || exportAs.error || problem || (loaded !== null && detail.data && loaded !== detail.data.version?.version)) && (
        <div className="space-y-1 border-b border-line bg-panel/60 px-3 py-2 text-[12.5px]" role="status">
          {notice && <p className="text-ink">{notice}</p>}
          {problem && <p className="text-warn">{problem}</p>}
          {loaded !== null && detail.data && loaded !== detail.data.version?.version && <p className="text-mute">{w("ed.olderVersion", { v: loaded })}</p>}
          {[save.error, approve.error, importFile.error, exportAs.error].filter(Boolean).map((e, i) => <ErrorNote key={i} error={e} />)}
        </div>
      )}
      {aiOpen && <AiPanel onDraft={(d, p) => loadDraft(d, "ai", p)} onClose={() => setAiOpen(false)} />}
      {draft && <DraftInfo draft={draft} onClose={() => setDraft(null)} />}

      <div className="grid min-h-0 flex-1 grid-cols-1 lg:grid-cols-[176px_minmax(0,1fr)_380px]">
        <nav aria-label={w("ed.palette")} className="flex gap-1.5 overflow-x-auto border-b border-line p-2 lg:block lg:space-y-1 lg:overflow-y-auto lg:border-b-0 lg:border-r">
          <p className={`${sectionTitle} hidden px-1 pb-1 lg:block`}>{w("ed.palette")}</p>
          {(catalog.data?.nodes ?? []).map((c) => (
            <button key={c.type} type="button" onClick={() => addNode(c.type)} title={c.description} data-testid={`add-${c.type}`}
              disabled={c.type === "trigger" && def.nodes.some((n) => n.type === "trigger")}
              className="flex shrink-0 items-center gap-1.5 rounded-md border border-line bg-canvas px-2 py-1.5 text-left text-[12.5px] text-ink hover:border-accent/40 disabled:opacity-40 lg:w-full">
              <Plus size={12} />{c.label}
            </button>
          ))}
          {catalog.error && <ErrorNote error={catalog.error} />}
        </nav>
        <div className="h-[460px] min-h-0 border-b border-line lg:h-full lg:border-b-0" aria-label={w("ed.canvas")} role="region">
          {wid && loaded === null ? (
            <p className="p-4 text-[12.5px] text-mute" role="status">{detail.error ? "" : "…"}</p>
          ) : (
          <ReactFlow key={canvasKey} nodes={rfNodes} edges={rfEdges} nodeTypes={NODE_TYPES} onNodesChange={onNodesChange} onEdgesChange={onEdgesChange}
            onConnect={onConnect} isValidConnection={(c) => !!c.source && !!c.target && connectionProblem(def, c.source, c.target, toHandle(c.sourceHandle ?? null)) === null}
            onPaneClick={() => setSelected(null)} fitView fitViewOptions={{ padding: 0.2 }} minZoom={0.3} proOptions={{ hideAttribution: true }} deleteKeyCode={["Delete"]}>
            <Background gap={18} size={1} />
            <Controls showInteractive={false} />
          </ReactFlow>
          )}
          {detail.error && <div className="p-3"><ErrorNote error={detail.error} /></div>}
        </div>
        <aside className="min-h-0 overflow-y-auto border-line lg:border-l">
          <div className="sticky top-0 z-10 border-b border-line bg-canvas px-2 pt-2">
            <Tabs value={panel} onChange={setPanel} label={w("ed.node")} items={[
              { id: "node", label: w("ed.node") }, { id: "validation", label: w("ed.report"), count: report?.summary.failed },
              { id: "test", label: w("test.title") }, { id: "versions", label: w("ed.version"), count: detail.data?.versions }]} />
          </div>
          <div className="space-y-4 p-3">
            {panel === "node" && <NodePanel def={def} sel={sel} setSelected={setSelected} update={update} tryConnect={tryConnect} />}
            {panel === "validation" && validationError ? <ErrorNote error={validationError} /> : null}
            {panel === "validation" && <ReportPanel report={report} onPick={(id) => { setSelected(id); setPanel("node"); }} />}
            {panel === "test" && <TestPanel wid={wid} version={loaded} dirty={dirty} approved={approved} report={report}
              run={run.data ?? null} onStarted={setRunId} />}
            {panel === "versions" && (
              <ol className="space-y-1.5">
                {(detail.data?.history ?? []).map((h) => (
                  <li key={h.id}>
                    <button type="button" onClick={() => loadVersion.mutate(h.version)} aria-current={h.version === loaded ? "true" : undefined}
                      className={`flex w-full flex-wrap items-center gap-2 rounded-md border px-2.5 py-1.5 text-left text-[12.5px] ${h.version === loaded ? "border-accent/50 bg-accent/5" : "border-line hover:bg-hover/60"}`}>
                      <span className="font-mono">v{h.version}</span>
                      <Pill tone={h.status === "valid" ? "ok" : "bad"}>{w(h.status === "valid" ? "wf.status.valid" : "wf.status.invalid")}</Pill>
                      {h.approved_at && <Pill tone="ok">{w("wf.approved")}</Pill>}
                      <span className="text-faint">{h.source}{h.note ? ` · ${h.note}` : ""}</span>
                    </button>
                  </li>
                ))}
                {!wid && <p className="text-[12.5px] text-mute">{w("test.saveFirst")}</p>}
              </ol>
            )}
          </div>
        </aside>
      </div>
    </div>
  );
}

function NodePanel({ def, sel, setSelected, update, tryConnect }: {
  def: Definition; sel: Definition["nodes"][number] | null; setSelected: (id: string | null) => void;
  update: (fn: (d: Definition) => Definition) => void; tryConnect: (s: string, t: string, h: ReturnType<typeof toHandle>) => void;
}) {
  const w = useW();
  const [idText, setIdText] = useState(sel?.id ?? "");
  useEffect(() => setIdText(sel?.id ?? ""), [sel?.id]);
  const [from, setFrom] = useState(""), [out, setOut] = useState("out"), [to, setTo] = useState("");
  const fromNode = def.nodes.find((n) => n.id === from);
  return (
    <>
      <div>
        <label htmlFor="node-pick" className={`${sectionTitle} mb-1 block`}>{w("ed.nodes")}</label>
        <select id="node-pick" value={sel?.id ?? ""} onChange={(e) => setSelected(e.target.value || null)} className={`${field} text-[13px]`}>
          <option value="">—</option>
          {def.nodes.map((n) => <option key={n.id} value={n.id}>{n.id} ({n.type})</option>)}
        </select>
      </div>
      {!sel ? <p className="text-[12.5px] text-mute">{w("ed.noSelection")}</p> : (
        <section className="space-y-3" aria-label={w("ed.node")} data-testid="node-config">
          <div className="grid grid-cols-2 gap-2">
            <div>
              <label htmlFor="node-id" className="mb-1 block text-xs font-medium text-mute">{w("ed.id")}</label>
              <input id="node-id" value={idText} onChange={(e) => setIdText(e.target.value)}
                onBlur={() => {
                  const next = idText.trim();
                  if (next !== sel.id && NODE_ID_RE.test(next) && !def.nodes.some((n) => n.id === next)) { update((d) => renameNode(d, sel.id, next)); setSelected(next); }
                  else setIdText(sel.id);
                }}
                className={`${field} font-mono text-[12.5px]`} />
            </div>
            <div>
              <label htmlFor="node-label" className="mb-1 block text-xs font-medium text-mute">{w("ed.label")}</label>
              <input id="node-label" value={sel.label ?? ""} maxLength={80}
                onChange={(e) => update((d) => ({ ...d, nodes: d.nodes.map((n) => (n.id === sel.id ? { ...n, label: e.target.value } : n)) }))}
                className={`${field} text-[13px]`} />
            </div>
          </div>
          <NodeConfig key={sel.id} node={sel} onChange={(config) => update((d) => ({ ...d, nodes: d.nodes.map((n) => (n.id === sel.id ? { ...n, config } : n)) }))} />
          <p className="text-[11.5px] text-mute">{w("ed.refsHelp")}</p>
          <Button size="sm" onClick={() => { update((d) => removeNode(d, sel.id)); setSelected(null); }}><Cross size={12} />{w("ed.removeNode")}</Button>
        </section>
      )}
      <section aria-label={w("ed.connect")} className="space-y-2 border-t border-line pt-3">
        <p className={sectionTitle}>{w("ed.connect")}</p>
        <div className="grid grid-cols-3 gap-1.5">
          <select aria-label={w("ed.from")} value={from} onChange={(e) => { setFrom(e.target.value); setOut("out"); }} className={`${field} px-1.5 text-[12px]`}>
            <option value="">{w("ed.from")}</option>
            {def.nodes.filter((n) => n.type !== "output").map((n) => <option key={n.id} value={n.id}>{n.id}</option>)}
          </select>
          <select aria-label={w("ed.output")} value={out} onChange={(e) => setOut(e.target.value)} className={`${field} px-1.5 text-[12px]`}>
            {(fromNode ? sourceHandles(fromNode.type) : ["out"]).map((h) => <option key={h} value={h}>{h === "out" ? "next" : h}</option>)}
          </select>
          <select aria-label={w("ed.to")} value={to} onChange={(e) => setTo(e.target.value)} className={`${field} px-1.5 text-[12px]`}>
            <option value="">{w("ed.to")}</option>
            {def.nodes.filter((n) => n.type !== "trigger" && n.id !== from).map((n) => <option key={n.id} value={n.id}>{n.id}</option>)}
          </select>
        </div>
        <Button size="sm" disabled={!from || !to} onClick={() => tryConnect(from, to, toHandle(fromNode?.type === "condition" && out === "out" ? "true" : out))}>{w("ed.add")}</Button>
        <ul className="space-y-1 text-[12px]" aria-label={w("ed.connections")}>
          {def.edges.map((e) => (
            <li key={e.id} className="flex items-center gap-1.5">
              <span className="font-mono text-mute">{e.source} {e.source_handle ? `[${e.source_handle}]` : ""} → {e.target}</span>
              <button type="button" aria-label={w("ed.removeEdge", { id: e.id })} onClick={() => update((d) => ({ ...d, edges: d.edges.filter((x) => x.id !== e.id) }))}
                className="ml-auto rounded p-0.5 text-faint hover:bg-hover hover:text-bad"><Cross size={11} /></button>
            </li>
          ))}
        </ul>
      </section>
    </>
  );
}

function ReportPanel({ report, onPick }: { report: WfReport | null; onPick: (id: string) => void }) {
  const w = useW();
  if (!report) return <p className="text-[12.5px] text-mute">{w("ed.reportPending")}</p>;
  const layerTone = (s: string) => (s === "pass" || s === "passed" || s === "approved" ? "ok" : s === "fail" || s === "failed" ? "bad" : s === "warn" ? "warn" : "mute");
  return (
    <section className="space-y-3" aria-label={w("ed.report")} data-testid="wf-report" data-status={report.status}>
      <ul className="grid grid-cols-2 gap-1.5 text-[12px]">
        {(["static", "security", "execution", "approval"] as const).map((l) => (
          <li key={l} className="flex flex-col gap-1 rounded-md border border-line px-2 py-1.5">
            <span className="text-mute">{w(`ed.layer.${l}`)}</span>
            <span data-layer={l}><Pill tone={layerTone(report.layers[l])}>{report.layers[l]}</Pill></span>
          </li>
        ))}
      </ul>
      <p className="text-[12px] text-ink">{w("ed.runnable", { test: w(report.runnable.test ? "ed.yes" : "ed.no"), run: w(report.runnable.run ? "ed.yes" : "ed.no") })}</p>
      <p className="text-[12px] text-mute">{w("ed.issues", { f: report.summary.failed, w: report.summary.warnings, p: report.summary.passed })}</p>
      <ul className="space-y-1">
        {report.checks.filter((c) => c.status !== "pass").concat(report.checks.filter((c) => c.status === "pass")).map((c, i) => (
          <li key={i} className={`rounded border px-2 py-1 text-[12px] ${c.status === "fail" ? "border-bad/30 bg-bad/5" : c.status === "warn" ? "border-warn/30 bg-warn/5" : "border-line"}`}>
            <span className={c.status === "fail" ? "text-bad" : c.status === "warn" ? "text-warn" : "text-ok"}>{c.status}</span>{" "}
            <span className="text-faint">{c.layer}</span>{" "}
            {c.node ? <button type="button" className="font-mono text-accent-ink hover:underline" onClick={() => onPick(c.node!)}>{c.node}</button> : null}{" "}
            <span className="text-ink">{c.message}</span>
          </li>
        ))}
      </ul>
      <p className="text-[11.5px] text-mute">{report.note}</p>
    </section>
  );
}

function TestPanel({ wid, version, dirty, approved, report, run, onStarted }: {
  wid: string | null; version: number | null; dirty: boolean; approved: boolean; report: WfReport | null;
  run: Execution | null; onStarted: (id: string) => void;
}) {
  const w = useW();
  const [input, setInput] = useState("{}");
  const [expected, setExpected] = useState("");
  const [parseError, setParseError] = useState<string | null>(null);
  const start = useMutation({
    mutationFn: (mode: "test" | "run") => {
      let data: unknown;
      try { data = JSON.parse(input || "{}"); } catch (e) { throw new Error(w("ed.jsonError", { msg: (e as Error).message })); }
      if (!data || typeof data !== "object" || Array.isArray(data)) throw new Error(w("ed.jsonError", { msg: "the input must be a JSON object" }));
      return api<Execution>(`/studio/workflows/${wid}/executions`, { method: "POST", body: JSON.stringify({ input: data, mode, version }) });
    },
    onSuccess: (ex) => onStarted(ex.id),
  });
  let expectedValue: unknown, expectedOk = true;
  if (expected.trim()) { try { expectedValue = JSON.parse(expected); } catch { expectedOk = false; } }
  if (!wid || version === null || dirty) return <p className="text-[12.5px] text-mute" role="note">{w("test.saveFirst")}</p>;
  const running = start.isPending || (!!run && (run.status === "queued" || run.status === "running"));
  return (
    <section className="space-y-3" aria-label={w("test.title")}>
      <div>
        <label htmlFor="test-input" className="mb-1 block text-xs font-medium text-mute">{w("test.input")}</label>
        <textarea id="test-input" rows={5} value={input} spellCheck={false} onChange={(e) => { setInput(e.target.value); setParseError(null); }}
          className={`${field} font-mono text-[12px]`} />
      </div>
      <div>
        <label htmlFor="test-expected" className="mb-1 block text-xs font-medium text-mute">{w("test.expected")}</label>
        <textarea id="test-expected" rows={3} value={expected} spellCheck={false} onChange={(e) => setExpected(e.target.value)}
          aria-invalid={!expectedOk} className={`${field} font-mono text-[12px] ${expectedOk ? "" : "border-bad/60"}`} />
      </div>
      <div className="flex flex-wrap gap-1.5">
        <Button size="sm" variant="primary" disabled={running || report?.runnable.test === false} onClick={() => start.mutate("test")}>
          {running ? w("test.running") : run ? w("test.again") : w("test.run")}
        </Button>
        <Button size="sm" disabled={running || !approved || report?.runnable.run === false} title={approved ? undefined : w("ed.notApproved")}
          onClick={() => start.mutate("run")}>{w("ed.run")}</Button>
      </div>
      {parseError && <p className="text-[12px] text-bad">{parseError}</p>}
      {start.error && <ErrorNote error={start.error} />}
      {run && (
        <>
          {run.status === "completed" && expected.trim() && expectedOk && (
            <p data-testid="expected-compare" data-match={sameJson(run.output, expectedValue)} role="status"
              className={`text-[12.5px] font-medium ${sameJson(run.output, expectedValue) ? "text-ok" : "text-bad"}`}>
              {sameJson(run.output, expectedValue) ? w("test.match") : w("test.mismatch")}
            </p>
          )}
          <ExecutionView ex={run} />
        </>
      )}
    </section>
  );
}

function AiPanel({ onDraft, onClose }: { onDraft: (d: Draft, prompt: string) => void; onClose: () => void }) {
  const w = useW();
  const [prompt, setPrompt] = useState("");
  const gen = useMutation({
    mutationFn: () => api<Draft>("/studio/workflows/generate", { method: "POST", body: JSON.stringify({ prompt: prompt.trim() }) }),
    onSuccess: (d) => onDraft(d, prompt.trim()),
  });
  return (
    <section aria-label={w("ed.generate")} className="space-y-2 border-b border-line bg-accent/5 px-3 py-3">
      <label htmlFor="wf-ai" className="block text-[13px] font-medium text-ink">{w("ai.title")}</label>
      <textarea id="wf-ai" rows={3} value={prompt} placeholder={w("ai.placeholder")} onChange={(e) => setPrompt(e.target.value)} className={`${field} text-[13px]`} />
      <div className="flex flex-wrap items-center gap-2">
        <Button size="sm" variant="primary" disabled={prompt.trim().length < 10 || gen.isPending} onClick={() => gen.mutate()}>
          <Spark size={13} />{gen.isPending ? w("ai.going") : w("ai.go")}
        </Button>
        <Button size="sm" variant="quiet" onClick={onClose}>{w("test.cancel")}</Button>
        <span className="text-[11.5px] text-mute">{w("ai.notSaved")}</span>
      </div>
      {gen.error && <ErrorNote error={gen.error} />}
    </section>
  );
}

function DraftInfo({ draft, onClose }: { draft: Draft; onClose: () => void }) {
  const w = useW();
  const imported = !!draft.source_format;
  return (
    <section aria-label={imported ? w("imp.title") : w("ai.explanation")} data-testid="draft-info"
      className="space-y-1.5 border-b border-line bg-panel px-3 py-2 text-[12.5px]">
      <div className="flex items-start gap-2">
        <p className="font-medium text-ink">{imported ? `${w("imp.title")} (${draft.source_format})` : w("ai.explanation")}</p>
        <button type="button" onClick={onClose} aria-label={w("test.cancel")} className="ml-auto rounded p-0.5 text-faint hover:bg-hover"><Cross size={12} /></button>
      </div>
      {draft.explanation && <p className="text-ink">{draft.explanation}</p>}
      {draft.model && <p className="text-mute">{w("ai.model", { model: draft.model })}</p>}
      {draft.repaired && <p className="text-warn">{w("ai.repaired")}</p>}
      {draft.report.status === "invalid" && <p className="text-bad">{w("ai.invalid")}</p>}
      {!!draft.mapped?.length && <p className="text-mute">{w("imp.mapped")}: {draft.mapped.map((m) => `${m.node} → ${m.as}`).join(", ")}</p>}
      {!!draft.unmapped?.length && (
        <ul className="text-bad">{draft.unmapped.map((u) => <li key={u.node}>{w("imp.unmapped")}: {u.node} ({u.type}) — {u.reason}</li>)}</ul>
      )}
      {!!draft.warnings?.length && (
        <details><summary className="cursor-pointer text-warn">{w("imp.warnings")} ({draft.warnings.length})</summary>
          <ul className="list-disc pl-5 text-mute">{draft.warnings.map((x, i) => <li key={i}>{x}</li>)}</ul></details>
      )}
      <p className="text-[11.5px] text-mute">{w("ai.notSaved")}</p>
    </section>
  );
}

export function openWorkflow(id: string) { go("workflows", id); }
