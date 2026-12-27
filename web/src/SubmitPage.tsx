import { useState } from "react";
import type { Call, Me, Run, Sample } from "./api";
import { useLoad } from "./useLoad";
import { words } from "./words";

export function SubmitPage({ call, me, onDone }: { call: Call; me: Me; onDone: () => void }) {
  const { data: samples } = useLoad<Sample[]>(call, "/samples");
  const [text, setText] = useState("");
  const [sender, setSender] = useState("");
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState("");
  const types = [...new Set(samples?.map((s) => s.type))];

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    setBusy(true);
    setProblem("");
    try {
      const run = await call<Run>("/runs", { text, sender: sender.trim() || null });
      onDone();
      window.location.hash = `#/run/${run.id}`;
    } catch (error) {
      setProblem((error as Error).message);
      setBusy(false);
    }
  }

  return (
    <>
      <h1>New document</h1>
      <form className="new" onSubmit={submit}>
        {types.length > 0 && (
          <label>
            Start from a sample
            <select
              defaultValue=""
              onChange={(e) => {
                const sample = samples?.find((s) => s.id === e.target.value);
                setText(sample?.text ?? "");
                setSender(sample?.sender ?? "");
              }}
            >
              <option value="">Choose a sample</option>
              {types.map((type) => (
                <optgroup key={type} label={words(type)}>
                  {samples
                    ?.filter((s) => s.type === type)
                    .map((s) => (
                      <option key={s.id} value={s.id}>
                        {words(s.id)}: {s.scenario.replaceAll("_", " ")}
                      </option>
                    ))}
                </optgroup>
              ))}
            </select>
          </label>
        )}
        <label>
          Sender’s email address
          <input type="email" value={sender} onChange={(e) => setSender(e.target.value)} />
        </label>
        <label>
          Text of the document
          <textarea required rows={16} maxLength={20000} value={text} onChange={(e) => setText(e.target.value)} />
        </label>
        {me.role === "approver" && <p className="hint">You cannot approve a document that you send in yourself.</p>}
        {problem && <p role="alert">{problem}</p>}
        <button disabled={busy || !text.trim()}>{busy ? "Reading and checking…" : "Read and check"}</button>
      </form>
    </>
  );
}
