import { describe, expect, it } from "vitest";
import { connect, connectionProblem, emptyDefinition, newNode, removeNode, renameNode, sameJson, sourceHandles, uniqueId } from "./graph";
import { parseScalar } from "./NodeConfig";
import type { Definition } from "./types";

const base = (): Definition => {
  let d = emptyDefinition();
  d = { ...d, nodes: [...d.nodes, newNode("condition", d)] };
  d = { ...d, nodes: [...d.nodes, newNode("transform", d), newNode("output", d)] };
  return d;
};

describe("workflow graph helpers", () => {
  it("creates unique, valid node ids", () => {
    expect(uniqueId("Validate Customer!", [])).toBe("validate_customer");
    expect(uniqueId("transform", ["transform", "transform_2"])).toBe("transform_3");
    expect(uniqueId("123", [])).toBe("n_123");
    expect(base().nodes.map((n) => n.id)).toEqual(["start", "condition", "transform", "output"]);
  });

  it("mirrors the server's connection rules", () => {
    let d = base();
    expect(connectionProblem(d, "start", "start", null)).toMatch(/itself/);
    expect(connectionProblem(d, "transform", "start", null)).toMatch(/trigger/);
    expect(connectionProblem(d, "output", "transform", null)).toMatch(/ends a path/);
    expect(connectionProblem(d, "condition", "transform", null)).toMatch(/true' or 'false/);
    expect(connectionProblem(d, "transform", "output", "true")).toMatch(/only conditions/);
    d = connect(d, "start", "condition", null);
    d = connect(d, "condition", "transform", "true");
    expect(connectionProblem(d, "condition", "transform", "true")).toMatch(/already connected/);
    expect(connectionProblem(d, "transform", "condition", null)).toMatch(/loop/);
    d = connect(d, "transform", "output", "error");
    expect(connectionProblem(d, "transform", "condition", "error")).toMatch(/already has an error|loop/);
    expect(connectionProblem(d, "condition", "output", "false")).toBeNull();
    expect(d.edges.map((e) => e.id)).toEqual(["e1", "e2", "e3"]);
  });

  it("offers the right outputs per node type", () => {
    expect(sourceHandles("condition")).toEqual(["true", "false", "error"]);
    expect(sourceHandles("output")).toEqual([]);
    expect(sourceHandles("trigger")).toEqual(["out"]);
    expect(sourceHandles("skill")).toEqual(["out", "error"]);
  });

  it("renames a node everywhere it is referenced, and removes it with its connections", () => {
    let d = base();
    d = connect(connect(d, "start", "transform", null), "transform", "output", null);
    d.nodes = d.nodes.map((n) => (n.id === "output" ? { ...n, config: { output: { a: "{{nodes.transform.output.x}}", b: ["{{ nodes.transform.output }}"], c: "{{nodes.transformer.output}}" } } } : n));
    const r = renameNode(d, "transform", "shape");
    expect(r.nodes.find((n) => n.id === "output")!.config).toEqual({ output: { a: "{{nodes.shape.output.x}}", b: ["{{nodes.shape.output }}"], c: "{{nodes.transformer.output}}" } });
    expect(r.edges.map((e) => `${e.source}>${e.target}`)).toEqual(["start>shape", "shape>output"]);
    const gone = removeNode(r, "shape");
    expect(gone.nodes.map((n) => n.id)).not.toContain("shape");
    expect(gone.edges).toEqual([]);
  });

  it("parses scalar inputs and compares JSON regardless of key order", () => {
    expect(parseScalar("100")).toBe(100);
    expect(parseScalar("true")).toBe(true);
    expect(parseScalar("{{input.total}}")).toBe("{{input.total}}");
    expect(parseScalar("1e5x")).toBe("1e5x");
    expect(sameJson({ a: 1, b: [1, { c: 2, d: 3 }] }, { b: [1, { d: 3, c: 2 }], a: 1 })).toBe(true);
    expect(sameJson({ a: 1 }, { a: "1" })).toBe(false);
  });
});
