import { type FormEvent, useEffect, useState } from "react";
import type { NameStep } from "../state/types";
import type { Shop } from "../state/useShop";
import { words } from "../words";
import "./NameField.css";

const LONGEST = 24; // the server's limit

/** A new customer's name, asked once after the order. What she hears fills the field; typing and Save do the same. */
export function NameField({ shop, step }: { shop: Shop; step: NameStep }) {
  const [name, setName] = useState(step.name);
  const [busy, setBusy] = useState(false);
  useEffect(() => setName(step.name), [step]);
  const ask = words(shop.state.lang).name;
  const question = step.state === "saved" || step.state === "closed" ? "" : ask[step.state](step.name);

  const answer = (a: Parameters<Shop["answerName"]>[0]) => {
    setBusy(true);
    shop.answerName(a, () => setBusy(false));
  };
  const save = (e: FormEvent) => {
    e.preventDefault();
    if (name.trim().length > 1) answer({ name: name.trim() });
  };
  if (step.state === "known") {
    return (
      <div className="name-field" role="group" aria-label="Your name">
        <p>{question}</p>
        <div>
          <button className="primary" disabled={busy} onClick={() => answer({ yes: true })}>Yes, that's me</button>
          <button className="ghost" disabled={busy} onClick={() => answer({ yes: false })}>No</button>
        </div>
      </div>
    );
  }
  return (
    <form className="name-field" onSubmit={save} aria-label="Your name">
      <label htmlFor="customer-name">{question}</label>
      <div>
        <input id="customer-name" value={name} maxLength={LONGEST} onChange={(e) => setName(e.target.value)} placeholder="Name" autoComplete="off" autoCapitalize="words" spellCheck={false} />
        <button className="primary" disabled={busy || name.trim().length < 2}>Save</button>
        <button type="button" className="ghost" disabled={busy} onClick={() => answer(null)}>No thanks</button>
      </div>
    </form>
  );
}
