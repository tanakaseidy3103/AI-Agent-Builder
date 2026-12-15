import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, render, screen, within } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { LangProvider } from "../i18n";
import { Evaluations } from "./Evaluations";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

async function evaluation(overrides: Record<string, unknown>) {
  const version = {
    version_id: "v1", version: "1.0.0", status: "validated", kind: "code", origin: "generated",
    model: null, runs: 1, tests_total: 0, tests_passed: 0, tests_skipped: 0, evals_total: 0,
    evals_passed: 0, sandbox_status: "not_run", success_rate: null, duration_ms: 0,
    validated_at: "2026-12-15T00:00:00Z", criteria: [], repair_rounds: 0, ...overrides,
  };
  vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify([
    { slug: "example", name: "Example", versions: [version] },
  ]), { headers: { "content-type": "application/json" } })));
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(<QueryClientProvider client={client}><LangProvider lang="en"><Evaluations /></LangProvider></QueryClientProvider>);
  return screen.findByTestId("eval-example-1.0.0");
}

it("does not show passing checks when no tests or cases ran", async () => {
  const card = await evaluation({});
  expect(within(card).getAllByText("not run")).toHaveLength(2);
  expect(within(card).queryByTitle("passed")).toBeNull();
  expect(card.querySelector('[data-level="tested"]')?.getAttribute("data-reached")).toBe("false");
});

it("separates skipped tests from failures after a completed sandbox run", async () => {
  const card = await evaluation({
    tests_total: 4, tests_passed: 1, tests_skipped: 2, evals_total: 1, evals_passed: 1, sandbox_status: "ran",
  });
  expect(within(card).getByTitle("failed").textContent).toBe("✗ 1");
  expect(within(card).getByTitle("skipped").textContent).toBe("2 skipped");
  expect(card.querySelector('[data-level="tested"]')?.getAttribute("data-reached")).toBe("true");
});

it("does not mark an incomplete sandbox as tested or present its cases as completed", async () => {
  const card = await evaluation({
    tests_total: 1, tests_passed: 1, tests_skipped: 0, evals_total: 2, evals_passed: 0, sandbox_status: "error",
  });
  expect(within(card).getByText("not completed")).toBeTruthy();
  expect(card.querySelector('[data-level="tested"]')?.getAttribute("data-reached")).toBe("false");
});

it("does not infer failed or skipped counts from incomplete historical test records", async () => {
  const card = await evaluation({ tests_total: 3, tests_passed: 1, tests_skipped: null, sandbox_status: null });
  expect(within(card).queryByTitle("failed")).toBeNull();
  expect(within(card).getByText("results incomplete")).toBeTruthy();
});
