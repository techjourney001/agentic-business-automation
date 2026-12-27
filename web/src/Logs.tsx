import type { Action, Audit, Call } from "./api";
import { useLoad } from "./useLoad";
import { pounds, time, words } from "./words";

const describe = ({ kind, payload: p }: Action) =>
  kind === "payment"
    ? `${pounds(Number(p.amount_pence))} to ${p.vendor_name} for ${p.invoice_number}`
    : kind === "email"
      ? `To ${p.to}: ${p.subject}`
      : `${p.company_name} (${p.country})`;

export function ActionsPage({ call }: { call: Call }) {
  const { data, problem } = useLoad<Action[]>(call, "/actions");
  return (
    <>
      <h1>Approved actions</h1>
      <p className="hint">Connectors to the payment, mail and supplier systems collect their work here. In this demo nothing leaves the application.</p>
      {problem && <p role="alert">{problem}</p>}
      {data?.length === 0 && <p className="empty">Nothing was approved yet.</p>}
      {data && data.length > 0 && (
        <div className="scroll">
          <table>
            <thead>
              <tr>
                <th>Approval</th>
                <th>Type</th>
                <th>Action</th>
                <th>Approved</th>
              </tr>
            </thead>
            <tbody>
              {data.map((a) => (
                <tr key={a.approval_id}>
                  <td>{a.approval_id}</td>
                  <td>{words(a.kind)}</td>
                  <td>{describe(a)}</td>
                  <td>{time(a.at)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </>
  );
}

export function AuditPage({ call }: { call: Call }) {
  const { data, problem } = useLoad<Audit>(call, "/audit");
  return (
    <>
      <h1>Audit log</h1>
      {problem && <p role="alert">{problem}</p>}
      {data && (
        <>
          <p className={data.intact ? "intact" : undefined} role={data.intact ? undefined : "alert"}>
            {data.intact ? "The chain is intact: no line was changed or removed." : "The chain is broken: a line was changed or removed."}
          </p>
          <div className="scroll">
            <table>
              <thead>
                <tr>
                  <th>Line</th>
                  <th>Time</th>
                  <th>Person</th>
                  <th>Event</th>
                  <th>Document</th>
                  <th>Details</th>
                </tr>
              </thead>
              <tbody>
                {data.lines.map((line) => (
                  <tr key={line.id}>
                    <td>{line.id}</td>
                    <td>{time(line.at)}</td>
                    <td>{line.person}</td>
                    <td>{words(line.event)}</td>
                    <td>{line.run_id && <a href={`#/run/${line.run_id}`}>{line.run_id}</a>}</td>
                    <td>
                      {Object.entries(JSON.parse(line.detail) as Record<string, string | number | null>)
                        .filter(([, value]) => value !== null)
                        .map(([name, value]) => `${words(name)}: ${String(value).replaceAll("_", " ")}`)
                        .join(", ")}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}
    </>
  );
}
