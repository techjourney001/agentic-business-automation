import { cleanup, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import type { Run } from "./api";
import { App } from "./App";
import { Original } from "./RunPage";

const run = (approval: Partial<Run["approval"]> | null, more: Partial<Run> = {}): Run =>
  ({
    id: 7, at: "2026-12-27T10:00:00+00:00", submitted_by: "Ana", sender: "a@b.example", task_type: "invoice", title: "INV-1 · Shop Ltd",
    status: "proposed", reason: null, model: "offline-rules", cost_usd: 0, seconds: 0.1, closed_by: null, closed_at: null, note: null,
    text: "Invoice INV-1\nTotal £12.00", result: { steps: [], fields: { total_amount: 12 }, found_at: { total_amount: [21, 26] } },
    approval: approval && {
      id: 3, kind: "payment", summary: "Pay £12.00 to Shop Ltd", payload: { amount_pence: 1200, sort_code: "00-00-01", account_number: "00001201" },
      status: "waiting", requested_by: "Ana", decided_by: null, decided_at: null, note: null, ...approval,
    },
    ...more,
  }) as Run;

let answers: Record<string, unknown>;
let requests: { path: string; init: RequestInit }[];

function signIn(name: string, role: string, answer: Run) {
  sessionStorage.setItem("sign-in", JSON.stringify({ demo: name }));
  window.location.hash = "#/run/7";
  answers = {
    "/api/me": { name, role, spent_today_usd: 0, daily_limit_usd: 1, model: "offline-rules" },
    "/api/runs/7": answer,
    "/api/approvals/3/approve": { status: "approved" },
    "/api/sign-in": { demo_people: { Ana: "preparer" } },
  };
}

beforeEach(() => {
  requests = [];
  vi.stubGlobal("fetch", async (path: string, init: RequestInit = {}) => {
    requests.push({ path, init });
    return path in answers
      ? new Response(JSON.stringify(answers[path]))
      : new Response(JSON.stringify({ detail: "A valid key is needed" }), { status: 401 });
  });
});
afterEach(() => {
  cleanup();
  sessionStorage.clear();
});

test("an approver approves, and the decision is sent as that person", async () => {
  signIn("Ben", "approver", run({}));
  render(<App />);
  await userEvent.click(await screen.findByRole("button", { name: "Approve" }));
  await waitFor(() => expect(requests.some((r) => r.path === "/api/approvals/3/approve")).toBe(true));
  const sent = requests.find((r) => r.path === "/api/approvals/3/approve")!;
  expect(sent.init).toMatchObject({ method: "POST", headers: { "X-Demo-Person": "Ben" } });
  expect(screen.getByText("00-00-01, 00001201")).toBeTruthy();
});

test.each([
  ["Ana", "preparer", "Only an approver can decide."],
  ["Ana", "approver", "You sent this document in, so another approver must decide."],
])("%s as %s cannot decide", async (name, role, message) => {
  signIn(name, role, run({}));
  render(<App />);
  expect(await screen.findByText(message)).toBeTruthy();
  expect(screen.queryByRole("button", { name: "Approve" })).toBeNull();
});

test("a refused decision shows the reason of the server", async () => {
  signIn("Ben", "approver", run({}));
  delete answers["/api/approvals/3/approve"];
  render(<App />);
  await userEvent.click(await screen.findByRole("button", { name: "Approve" }));
  expect((await screen.findByRole("alert")).textContent).toBe("A valid key is needed");
});

test("a stopped invoice shows the cause, its evidence and the next step", async () => {
  const investigation = {
    cause: { text: "The bank account is new.", evidence: ["F1"] }, findings: [], next_step: "call_known_number", note: null,
  };
  signIn("Ben", "approver", run(null, {
    status: "flagged", reason: "bank_details_changed", result: { steps: [], investigation, facts: { F1: "Another account" }, searches: [] },
  }));
  render(<App />);
  expect(await screen.findByText(/The bank account is new/)).toBeTruthy();
  expect(screen.getByText(/not one from the document/)).toBeTruthy();
  expect(screen.getByTitle("Another account").textContent).toBe("F1");
  expect(screen.queryByRole("button", { name: "Approve" })).toBeNull();
});

test("a wrong key returns to the sign-in page", async () => {
  signIn("Eve", "approver", run({}));
  delete answers["/api/me"];
  render(<App />);
  expect((await screen.findByRole("alert")).textContent).toBe("A valid key is needed");
  expect(await screen.findByRole("button", { name: /Ana, preparer/ })).toBeTruthy();
  expect(sessionStorage.getItem("sign-in")).toBeNull();
});

test("marks stand in the right place, also after an emoji", () => {
  render(<Original text="😀 Total £12.00!" spans={{ total_amount: [9, 14] }} active="total_amount" />);
  expect(screen.getByText("12.00").className).toBe("active");
});

test("other bank details stand out, and a value that is not in the document has no mark", () => {
  const { container } = render(<Original text="Pay 00009797" spans={{ total_amount: null, other_bank_details_0: [4, 12] }} active={null} />);
  expect(screen.getByText("00009797").className).toBe("warning");
  expect(container.querySelectorAll("mark").length).toBe(1);
});

test("HTML in a document is shown as text", () => {
  const { container } = render(<Original text="<img src=x onerror=alert(1)>" spans={{}} active={null} />);
  expect(container.querySelector("img")).toBeNull();
});
