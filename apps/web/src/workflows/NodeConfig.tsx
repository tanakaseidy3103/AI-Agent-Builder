/** Configuration form for one node. Mappings are edited as JSON (validated as you type); scalar fields such as a
 * condition's sides accept numbers, true/false or text, including references like {{input.total}}. */
import { useQuery } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { api, type SkillRow, type VersionDetail } from "../api";
import { field } from "../workspace/kit";
import { useW } from "./i18n";
import type { WfNode } from "./types";

type Cfg = Record<string, unknown>;

export function parseScalar(text: string): unknown {
  const t = text.trim();
  if (t === "") return "";
  if (t === "true" || t === "false") return t === "true";
  if (t === "null") return null;
  if (/^-?\d+(\.\d+)?$/.test(t)) return Number(t);
  return text;
}
const showScalar = (v: unknown) => (v === undefined ? "" : typeof v === "string" ? v : JSON.stringify(v));

function Label({ htmlFor, children }: { htmlFor: string; children: string }) {
  return <label htmlFor={htmlFor} className="mb-1 block text-xs font-medium text-mute">{children}</label>;
}

/** A JSON value editor: keeps the text while it is invalid and reports the parse error instead of saving it. */
export function JsonField({ id, label, value, onChange, rows = 4, optional = false }: {
  id: string; label: string; value: unknown; onChange: (v: unknown) => void; rows?: number; optional?: boolean;
}) {
  const w = useW();
  const [text, setText] = useState(() => (value === undefined ? "" : JSON.stringify(value, null, 2)));
  const [error, setError] = useState<string | null>(null);
  useEffect(() => { setText(value === undefined ? "" : JSON.stringify(value, null, 2)); setError(null); }, [id]); // eslint-disable-line react-hooks/exhaustive-deps
  return (
    <div>
      <Label htmlFor={id}>{label}</Label>
      <textarea id={id} rows={rows} value={text} spellCheck={false} aria-invalid={!!error} aria-describedby={error ? `${id}-err` : undefined}
        onChange={(e) => {
          const t = e.target.value;
          setText(t);
          if (optional && t.trim() === "") { setError(null); onChange(undefined); return; }
          try { onChange(JSON.parse(t)); setError(null); } catch (err) { setError((err as Error).message); }
        }}
        className={`${field} font-mono text-[12px] ${error ? "border-bad/60" : ""}`} />
      {error && <p id={`${id}-err`} role="alert" className="mt-1 text-[11.5px] text-bad">{w("ed.jsonError", { msg: error })}</p>}
    </div>
  );
}

function Text({ id, label, value, onChange, multiline = false }: { id: string; label: string; value: string; onChange: (v: string) => void; multiline?: boolean }) {
  return (
    <div>
      <Label htmlFor={id}>{label}</Label>
      {multiline
        ? <textarea id={id} rows={4} value={value} onChange={(e) => onChange(e.target.value)} className={`${field} text-[13px]`} />
        : <input id={id} value={value} onChange={(e) => onChange(e.target.value)} className={`${field} text-[13px]`} />}
    </div>
  );
}

function Select({ id, label, value, options, onChange }: { id: string; label: string; value: string; options: [string, string, boolean?][]; onChange: (v: string) => void }) {
  return (
    <div>
      <Label htmlFor={id}>{label}</Label>
      <select id={id} value={value} onChange={(e) => onChange(e.target.value)} className={`${field} text-[13px]`}>
        {options.map(([v, l, disabled]) => <option key={v} value={v} disabled={disabled}>{l}</option>)}
      </select>
    </div>
  );
}

const OPS: [string, string][] = [["eq", "equals"], ["ne", "does not equal"], ["gt", ">"], ["gte", "≥"], ["lt", "<"], ["lte", "≤"],
  ["contains", "contains"], ["not_contains", "does not contain"], ["exists", "exists"], ["not_exists", "does not exist"],
  ["empty", "is empty"], ["not_empty", "is not empty"]];

export function NodeConfig({ node, onChange }: { node: WfNode; onChange: (config: Cfg) => void }) {
  const c = node.config;
  const set = (k: string, v: unknown) => {
    const next = { ...c };
    if (v === undefined) delete next[k]; else next[k] = v;
    onChange(next);
  };
  const id = (k: string) => `cfg-${node.id}-${k}`;
  switch (node.type) {
    case "trigger":
      return (
        <div className="space-y-3">
          <Select id={id("kind")} label="Trigger" value={String(c.kind ?? "manual")} onChange={(v) => set("kind", v)}
            options={[["manual", "Manual (run or test from the Studio)"], ["webhook", "Webhook (not implemented)", true], ["schedule", "Schedule (not implemented)", true]]} />
          <JsonField id={id("input_schema")} label="Input schema (optional JSON Schema)" value={c.input_schema} optional onChange={(v) => set("input_schema", v)} />
        </div>
      );
    case "skill":
      return <SkillConfig node={node} set={set} onChange={onChange} />;
    case "ai":
      return (
        <div className="space-y-3">
          <Text id={id("prompt")} label="Prompt" multiline value={String(c.prompt ?? "")} onChange={(v) => set("prompt", v)} />
          <Text id={id("system")} label="System instructions (optional)" multiline value={String(c.system ?? "")} onChange={(v) => set("system", v || undefined)} />
        </div>
      );
    case "transform":
    case "output":
      return <JsonField id={id("output")} label={node.type === "output" ? "Workflow result (JSON)" : "New object (JSON)"} rows={7} value={c.output} onChange={(v) => set("output", v)} />;
    case "condition":
      return (
        <div className="space-y-3">
          <Text id={id("left")} label="Left value" value={showScalar(c.left)} onChange={(v) => set("left", parseScalar(v))} />
          <Select id={id("op")} label="Operator" value={String(c.op ?? "eq")} options={OPS} onChange={(v) => set("op", v)} />
          <Text id={id("right")} label="Right value" value={showScalar(c.right)} onChange={(v) => set("right", parseScalar(v))} />
        </div>
      );
    case "http": {
      const mock = c.mock_response as { status?: number; body?: unknown } | undefined;
      return (
        <div className="space-y-3">
          <Select id={id("method")} label="Method" value={String(c.method ?? "GET")} onChange={(v) => set("method", v)}
            options={["GET", "POST", "PUT", "PATCH", "DELETE"].map((m) => [m, m])} />
          <Text id={id("url")} label="URL (literal host; references only in path/query)" value={String(c.url ?? "")} onChange={(v) => set("url", v)} />
          <JsonField id={id("body")} label="Body (optional JSON)" value={c.body} optional onChange={(v) => set("body", v)} />
          <label className="flex items-center gap-2 text-[13px] text-ink">
            <input type="checkbox" checked={!!mock} onChange={(e) => set("mock_response", e.target.checked ? { status: 200, body: {} } : undefined)} />
            Mock response for test runs (reported as MOCKED)
          </label>
          {mock && <JsonField id={id("mock")} label="Mock response {status, body}" value={mock} onChange={(v) => set("mock_response", v)} />}
        </div>
      );
    }
    case "database":
      return (
        <div className="space-y-3">
          <Select id={id("operation")} label="Operation" value={String(c.operation ?? "put")} onChange={(v) => set("operation", v)}
            options={[["put", "Save (put)"], ["get", "Read (get)"], ["list", "List"], ["delete", "Delete"]]} />
          <Text id={id("collection")} label="Collection" value={String(c.collection ?? "")} onChange={(v) => set("collection", v)} />
          {c.operation !== "list" && <Text id={id("key")} label="Key" value={showScalar(c.key)} onChange={(v) => set("key", v)} />}
          {c.operation === "put" && <JsonField id={id("value")} label="Value (JSON)" value={c.value} onChange={(v) => set("value", v)} />}
        </div>
      );
    case "notify":
      return (
        <div className="space-y-3">
          <Text id={id("recipient")} label="Recipient" value={String(c.recipient ?? "")} onChange={(v) => set("recipient", v)} />
          <Text id={id("message")} label="Message" multiline value={String(c.message ?? "")} onChange={(v) => set("message", v)} />
          <p className="text-[11.5px] text-mute">In-app notification (Executions page). Email and chat channels are not implemented.</p>
        </div>
      );
  }
}

function SkillConfig({ node, set, onChange }: { node: WfNode; set: (k: string, v: unknown) => void; onChange: (config: Cfg) => void }) {
  const c = node.config;
  const skills = useQuery({ queryKey: ["skills"], queryFn: () => api<SkillRow[]>("/studio/skills") });
  const row = skills.data?.find((s) => s.slug === c.skill);
  const detail = useQuery({ queryKey: ["version", row?.latest?.id], queryFn: () => api<VersionDetail>(`/studio/versions/${row!.latest!.id}`), enabled: !!row?.latest });
  const schema = detail.data?.manifest.input_schema as { required?: string[]; properties?: Record<string, unknown> } | undefined;
  const runnable = (s: SkillRow) => !!s.latest && (s.latest.status === "verified" || (s.latest.kind === "instructions" && s.latest.status === "validated"));
  const id = (k: string) => `cfg-${node.id}-${k}`;
  return (
    <div className="space-y-3">
      <Select id={id("skill")} label="Skill" value={String(c.skill ?? "")}
        onChange={(v) => { const r = skills.data?.find((s) => s.slug === v); onChange({ ...c, skill: v, version: r?.latest?.version }); }}
        options={[["", "Choose a Skill…"], ...(skills.data ?? []).map((s): [string, string, boolean] =>
          [s.slug, `${s.slug}@${s.latest?.version ?? "?"} · ${s.latest?.status ?? "no version"}${runnable(s) ? "" : " (not runnable)"}`, !runnable(s)])]} />
      <Text id={id("version")} label="Pinned version (empty = newest runnable)" value={String(c.version ?? "")} onChange={(v) => set("version", v || undefined)} />
      {schema?.required?.length ? <p className="text-[11.5px] text-mute">Required input: <span className="font-mono">{schema.required.join(", ")}</span></p> : null}
      <JsonField id={id("input")} label="Input (JSON)" rows={5} value={c.input} onChange={(v) => set("input", v)} />
    </div>
  );
}
