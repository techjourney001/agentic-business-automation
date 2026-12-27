import { useState } from "react";
import type { Approval, Call, Me, Run, Spans, Statement } from "./api";
import { useLoad } from "./useLoad";
import { FIELD_NAMES, NEXT_STEPS, pounds, reasonText, state, time, words } from "./words";

export function RunPage({ call, me, id }: { call: Call; me: Me; id: number }) {
  const { data: run, problem, reload } = useLoad<Run>(call, `/runs/${id}`);
  const [field, setField] = useState<string | null>(null);
  if (problem) return <p role="alert">{problem}</p>;
  if (!run) return <p>Loading…</p>;
  const { result, approval } = run;
  const [label, tone] = state(run, approval?.status);
  return (
    <>
      <div className="title">
        <h1>{run.title}</h1>
        <span className={`tag ${tone}`}>{label}</span>
      </div>
      {run.reason && <p className="reason">{reasonText(run.reason)}</p>}
      <div className="columns">
        <section className="paper" aria-label="Original document">
          <h2>Original</h2>
          {run.sender && <p className="hint">From {run.sender}</p>}
          <Original text={run.text} spans={result.found_at ?? {}} active={field} />
        </section>
        <div>
          {approval && <Decision call={call} me={me} approval={approval} onDone={reload} />}
          {result.investigation && <Findings result={result} />}
          {result.reply && !approval && (
            <section>
              <h2>Rejected draft</h2>
              <blockquote>{result.reply.reply}</blockquote>
            </section>
          )}
          {result.fields && <Fields fields={result.fields} spans={result.found_at ?? {}} onPoint={setField} />}
          {result.checks && (
            <section>
              <h2>Checks by rules</h2>
              <ul className="checks">
                {result.checks.map((check) => (
                  <li key={check.name} className={check.passed ? "passed" : "failed"}>
                    <strong>
                      {check.passed ? "Passed" : "Failed"}: {check.name}
                    </strong>
                    <span>{check.detail}</span>
                  </li>
                ))}
              </ul>
            </section>
          )}
          {result.sections && result.sections.length > 0 && (
            <section>
              <h2>Policy sections found</h2>
              {result.sections.map((s) => (
                <details key={s.source} open={result.reply?.sources.includes(s.source)}>
                  <summary>
                    {s.source.replace(".md#", ": ").replaceAll("_", " ")}
                    {result.reply?.sources.includes(s.source) && " (used)"}
                  </summary>
                  <p>{s.text}</p>
                </details>
              ))}
            </section>
          )}
          <Closing call={call} run={run} onDone={reload} />
          <p className="hint">
            {result.steps.map((s) => `${words(s.name)} (${s.actor})`).join(" → ")}. {run.model}, {run.seconds} s, $
            {run.cost_usd.toFixed(4)}. Sent in by {run.submitted_by}, {time(run.at)}.
          </p>
        </div>
      </div>
    </>
  );
}

/** The document with the values that the AI read marked where they stand. */
export function Original({ text, spans, active }: { text: string; spans: Spans; active: string | null }) {
  const characters = Array.from(text); // the server counts characters, JavaScript counts UTF-16 units
  const parts: React.ReactNode[] = [];
  let position = 0;
  const known = Object.entries(spans).flatMap(([name, span]) => (span ? [{ name, start: span[0], end: span[1] }] : []));
  for (const { name, start, end } of known.sort((a, b) => a.start - b.start)) {
    if (start < position) continue;
    const other = name.startsWith("other_bank_details");
    parts.push(characters.slice(position, start).join(""));
    parts.push(
      <mark key={name} className={other ? "warning" : active === name ? "active" : undefined} title={other ? FIELD_NAMES.other_bank_details : (FIELD_NAMES[name] ?? words(name))}>
        {characters.slice(start, end).join("")}
      </mark>,
    );
    position = end;
  }
  return (
    <pre>
      {parts}
      {characters.slice(position).join("")}
    </pre>
  );
}

function Fields({ fields, spans, onPoint }: { fields: NonNullable<Run["result"]["fields"]>; spans: Spans; onPoint: (name: string | null) => void }) {
  return (
    <section>
      <h2>Read by AI</h2>
      <dl className="fields">
        {Object.entries(fields).map(([name, value]) => (
          <div key={name} onMouseEnter={() => onPoint(name)} onMouseLeave={() => onPoint(null)} className={spans[name] ? "found" : undefined}>
            <dt>{FIELD_NAMES[name] ?? words(name)}</dt>
            <dd>{value === null ? "–" : typeof value === "boolean" ? (value ? "Yes" : "No") : typeof value === "number" ? value.toFixed(2) : value}{spans[name] === null && <strong className="missing"> Not in the document</strong>}</dd>
          </div>
        ))}
      </dl>
    </section>
  );
}

function Findings({ result }: { result: Run["result"] }) {
  const { cause, findings, next_step, note } = result.investigation!;
  const facts = result.facts ?? {};
  const line = (statement: Statement) => (
    <>
      {statement.text}{" "}
      {statement.evidence.map((id) => (
        <a key={id} className="evidence" href={`#fact-${id}`} title={facts[id]} onClick={(e) => show(e, id)}>
          {id}
        </a>
      ))}
    </>
  );
  const show = (event: React.MouseEvent, id: string) => {
    event.preventDefault();
    const fact = document.getElementById(`fact-${id}`);
    fact?.closest("details")?.setAttribute("open", "");
    fact?.scrollIntoView({ block: "center" });
  };
  return (
    <section>
      <h2>What the agent found</h2>
      <p className="cause">{line(cause)}</p>
      <ul>
        {findings.map((f) => (
          <li key={f.text}>{line(f)}</li>
        ))}
      </ul>
      <p>
        <strong>Next step:</strong> {NEXT_STEPS[next_step] ?? words(next_step)}
      </p>
      {note && <p className="hint">{note}</p>}
      <details>
        <summary>
          Facts and searches ({Object.keys(facts).length} facts, {result.searches?.length ?? 0} {result.searches?.length === 1 ? "search" : "searches"})
        </summary>
        <dl className="facts">
          {Object.entries(facts).map(([id, fact]) => (
            <div key={id} id={`fact-${id}`}>
              <dt>{id}</dt>
              <dd>{fact}</dd>
            </div>
          ))}
        </dl>
      </details>
    </section>
  );
}

function Decision({ call, me, approval, onDone }: { call: Call; me: Me; approval: Approval; onDone: () => Promise<void> }) {
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState("");
  const { payload } = approval;
  const why =
    me.role !== "approver" ? "Only an approver can decide." : approval.requested_by === me.name ? "You sent this document in, so another approver must decide." : "";

  async function decide(decision: "approve" | "reject") {
    setBusy(true);
    setProblem("");
    try {
      await call(`/approvals/${approval.id}/${decision}`, { note: note.trim() || null });
    } catch (error) {
      setProblem((error as Error).message);
    }
    await onDone();
    setBusy(false);
  }

  return (
    <section className="decision">
      <h2>{approval.summary}</h2>
      {approval.kind === "payment" && (
        <dl className="fields">
          <div>
            <dt>Amount</dt>
            <dd>{pounds(Number(payload.amount_pence))}</dd>
          </div>
          <div>
            <dt>To the account in our records</dt>
            <dd>
              {payload.sort_code}, {payload.account_number}
            </dd>
          </div>
        </dl>
      )}
      {approval.kind === "email" && (
        <>
          <p className="hint">
            To {payload.to} · {payload.subject}
          </p>
          <blockquote>{payload.body}</blockquote>
        </>
      )}
      {approval.status !== "waiting" ? (
        <p>
          {words(approval.status)} by {approval.decided_by}, {time(approval.decided_at!)}
          {approval.note && `: ${approval.note}`}
        </p>
      ) : why ? (
        <p>{why}</p>
      ) : (
        <>
          <label>
            Note (optional)
            <input value={note} maxLength={1000} onChange={(e) => setNote(e.target.value)} />
          </label>
          <div className="buttons">
            <button disabled={busy} onClick={() => decide("approve")}>
              Approve
            </button>
            <button className="second" disabled={busy} onClick={() => decide("reject")}>
              Reject
            </button>
          </div>
        </>
      )}
      {problem && <p role="alert">{problem}</p>}
    </section>
  );
}

function Closing({ call, run, onDone }: { call: Call; run: Run; onDone: () => Promise<void> }) {
  const [note, setNote] = useState("");
  const [problem, setProblem] = useState("");
  if (run.closed_at) {
    return (
      <p>
        Closed by {run.closed_by}, {time(run.closed_at)}: {run.note}
      </p>
    );
  }
  if (run.status === "proposed" || run.status === "rejected") return null;
  return (
    <form
      className="closing"
      onSubmit={(event) => {
        event.preventDefault();
        call(`/runs/${run.id}/close`, { note: note.trim() }).then(onDone, (error: Error) => setProblem(error.message));
      }}
    >
      <label>
        How was the case solved?
        <input value={note} maxLength={1000} onChange={(e) => setNote(e.target.value)} />
      </label>
      <button className="second" disabled={!note.trim()}>
        Close the case
      </button>
      {problem && <p role="alert">{problem}</p>}
    </form>
  );
}
