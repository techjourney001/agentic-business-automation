// The shapes that the API returns, and one function to call it.

export type Role = "preparer" | "approver";
export type Status = "proposed" | "flagged" | "rejected" | "escalated" | "error";
export type Kind = "payment" | "email" | "supplier";

export interface Me {
  name: string;
  role: Role;
  spent_today_usd: number;
  daily_limit_usd: number;
  model: string;
}

/** Where a value stands in the document, or null if the document does not contain it. */
export type Spans = Record<string, [number, number] | null>;

export interface Statement {
  text: string;
  evidence: string[];
}

export interface Approval {
  id: number;
  kind: Kind;
  summary: string;
  payload: Record<string, string | number | null>;
  status: "waiting" | "approved" | "rejected";
  requested_by: string;
  decided_by: string | null;
  decided_at: string | null;
  note: string | null;
}

interface RunBase {
  id: number;
  at: string;
  submitted_by: string;
  sender: string | null;
  task_type: "invoice" | "support" | "supplier" | null;
  title: string;
  status: Status;
  reason: string | null;
  model: string;
  cost_usd: number;
  seconds: number;
  closed_by: string | null;
  closed_at: string | null;
  note: string | null;
}

export interface RunLine extends RunBase {
  approval_id: number | null;
  summary: string | null;
  approval: Approval["status"] | null;
}

export interface Run extends RunBase {
  text: string;
  approval: Approval | null;
  result: {
    fields?: Record<string, string | number | boolean | null>;
    found_at?: Spans;
    checks?: { name: string; passed: boolean; detail: string }[];
    sections?: { source: string; text: string }[];
    reply?: { reply: string; sources: string[] };
    investigation?: {
      cause: Statement;
      findings: Statement[];
      next_step: string;
      note: string | null;
    };
    searches?: { tool: string; arguments: unknown; id?: string }[];
    facts?: Record<string, string>;
    steps: { name: string; actor: string; seconds: number }[];
  };
}

export interface Sample {
  id: string;
  type: string;
  scenario: string;
  sender: string | null;
  text: string;
}

export interface Action {
  approval_id: number;
  kind: Kind;
  payload: Approval["payload"];
  at: string;
}

export interface Audit {
  intact: boolean;
  lines: { id: number; at: string; person: string; event: string; run_id: number | null; detail: string }[];
}

export class ApiError extends Error {
  constructor(
    public status: number,
    message: string,
  ) {
    super(message);
  }
}

export type SignIn = { key: string } | { demo: string };
export type Call = <T>(path: string, body?: object) => Promise<T>;

/** Returns a function that calls the API as one person. With a body it sends a POST request. */
export function client(who: SignIn): Call {
  const identity: Record<string, string> = "key" in who ? { Authorization: `Bearer ${who.key}` } : { "X-Demo-Person": who.demo };
  return async (path, body) => {
    const response = await fetch(`/api${path}`, {
      method: body ? "POST" : "GET",
      headers: { ...identity, ...(body && { "Content-Type": "application/json" }) },
      body: body && JSON.stringify(body),
    }).catch(() => {
      throw new ApiError(0, "The server does not answer. Is it running?");
    });
    const content = await response.json().catch(() => null);
    if (!response.ok) {
      const detail = content?.detail;
      throw new ApiError(response.status, typeof detail === "string" ? detail : `The request failed (${response.status})`);
    }
    return content;
  };
}
