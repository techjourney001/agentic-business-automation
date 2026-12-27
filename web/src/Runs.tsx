import { useState } from "react";
import type { Call, Me, RunLine } from "./api";
import { needsPerson, reasonText, state, time, words } from "./words";
import { useLoad } from "./useLoad";

function Rows({ runs }: { runs: RunLine[] }) {
  return (
    <ul className="rows">
      {runs.map((run) => {
        const [label, tone] = state(run, run.approval);
        return (
          <li key={run.id}>
            <a href={`#/run/${run.id}`}>
              <span className="kind">{run.task_type ? words(run.task_type) : "Other"}</span>
              <span className="what">
                <strong>{run.title}</strong>
                <span>{run.status === "proposed" ? run.summary : reasonText(run.reason)}</span>
              </span>
              <span className="when">
                {run.submitted_by}, {time(run.at)}
              </span>
              <span className={`tag ${tone}`}>{label}</span>
            </a>
          </li>
        );
      })}
    </ul>
  );
}

export function TodoPage({ call, me }: { call: Call; me: Me }) {
  const { data, problem } = useLoad<RunLine[]>(call, "/runs");
  if (problem) return <p role="alert">{problem}</p>;
  if (!data) return <p>Loading…</p>;
  const waiting = data.filter((r) => r.approval === "waiting");
  const mine = waiting.filter((r) => me.role === "approver" && r.submitted_by !== me.name);
  const others = waiting.filter((r) => !mine.includes(r));
  const open = data.filter((r) => needsPerson(r) && r.approval !== "waiting");
  const groups: [string, RunLine[]][] = [
    ["Your decision", mine],
    ["Waiting for an approver", others],
    ["Needs a person", open],
  ];
  return (
    <>
      <h1>To do</h1>
      {groups.map(
        ([title, runs]) =>
          runs.length > 0 && (
            <section key={title}>
              <h2>
                {title} <span className="count">{runs.length}</span>
              </h2>
              <Rows runs={runs} />
            </section>
          ),
      )}
      {waiting.length + open.length === 0 && (
        <p className="empty">
          Nothing is waiting. <a href="#/new">Send in a document</a>
        </p>
      )}
    </>
  );
}

export function DocumentsPage({ call }: { call: Call }) {
  const { data, problem } = useLoad<RunLine[]>(call, "/runs");
  const [search, setSearch] = useState("");
  if (problem) return <p role="alert">{problem}</p>;
  const wanted = search.toLowerCase();
  const found = data?.filter((r) =>
    [r.title, r.submitted_by, r.summary ?? "", reasonText(r.reason), state(r, r.approval)[0]].join(" ").toLowerCase().includes(wanted),
  );
  return (
    <>
      <h1>All documents</h1>
      <label className="search">
        Search
        <input type="search" value={search} onChange={(e) => setSearch(e.target.value)} />
      </label>
      {found && (found.length ? <Rows runs={found} /> : <p className="empty">No document fits.</p>)}
    </>
  );
}
