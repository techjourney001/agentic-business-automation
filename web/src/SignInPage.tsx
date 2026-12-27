import { useEffect, useState } from "react";
import type { SignIn } from "./api";

const ROLES: Record<string, string> = {
  preparer: "Sends documents in and closes cases. Cannot approve.",
  approver: "Approves or rejects what others sent in.",
};

export function SignInPage({ problem, onSignIn }: { problem: string; onSignIn: (who: SignIn) => void }) {
  const [people, setPeople] = useState<Record<string, string>>({});
  const [key, setKey] = useState("");
  useEffect(() => {
    fetch("/api/sign-in")
      .then((r) => r.json())
      .then((r) => setPeople(r.demo_people))
      .catch(() => setPeople({}));
  }, []);
  return (
    <main className="sign-in">
      <h1>Back office desk</h1>
      <p>Invoices, supplier requests and customer messages: read by AI, checked by rules, approved by people.</p>
      {problem && <p role="alert">{problem}</p>}
      {Object.keys(people).length > 0 && (
        <section>
          <h2>Choose a demo person</h2>
          {Object.entries(people).map(([name, role]) => (
            <button key={name} className="person" onClick={() => onSignIn({ demo: name })}>
              <strong>
                {name}, {role}
              </strong>
              <span>{ROLES[role]}</span>
            </button>
          ))}
        </section>
      )}
      <form
        onSubmit={(event) => {
          event.preventDefault();
          onSignIn({ key: key.trim() });
        }}
      >
        <label>
          Personal key
          <input type="password" autoComplete="off" value={key} onChange={(e) => setKey(e.target.value)} />
        </label>
        <button disabled={!key.trim()}>Sign in</button>
      </form>
    </main>
  );
}
