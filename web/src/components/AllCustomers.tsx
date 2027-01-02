import { type FormEvent, useState } from "react";
import { lookOf } from "../goods";
import type { Customer } from "../state/types";
import { Avatar } from "./Avatar";
import { Dialog } from "./Dialog";
import { Pack } from "./Pack";
import "./AllCustomers.css";

/** Everybody, when they do not fit on the first screen. Enter takes the only one left. */
export function AllCustomers({ people, kind, choose, close }: { people: Customer[]; kind: (label: string) => string; choose: (c: Customer) => void; close: () => void }) {
  const [text, setText] = useState("");
  const wanted = text.trim().toLowerCase();
  const found = people.filter((c) => ` ${c.name.toLowerCase()}`.includes(` ${wanted}`));
  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (found.length === 1) choose(found[0]);
  };
  return (
    <Dialog title="All customers" close={close}>
      <form className="find" onSubmit={submit}>
        <input aria-label="Search by name" placeholder="Search by name" value={text} onChange={(e) => setText(e.target.value)} autoComplete="off" spellCheck={false} />
      </form>
      <ul className="everyone">
        {found.map((c) => (
          <li key={c.id}>
            <button onClick={() => choose(c)}>
              <Avatar customer={c} />
              <strong>{c.name}</strong>
              <span>
                {c.usual_items.length > 0 && <span className="sr-only">usually buys {c.usual_items.map((i) => lookOf(i).name).join(", ")}</span>}
                {c.usual_items.slice(0, 3).map((i) => <Pack key={i} label={i} category={kind(i)} />)}
              </span>
            </button>
          </li>
        ))}
      </ul>
      {!found.length && <p className="nobody" role="status">Nobody by that name yet.</p>}
    </Dialog>
  );
}
