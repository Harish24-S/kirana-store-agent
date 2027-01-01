import { UserPlus } from "lucide-react";
import { boardsOf, saidName } from "../goods";
import type { Shop } from "../state/useShop";
import { Shelf } from "./Shelf";
import "./Picker.css";

export function Picker({ shop }: { shop: Shop }) {
  const { state, choose } = shop;
  const regulars = state.customers.filter((c) => c.id !== 0);
  const walkIn = state.customers.find((c) => c.id === 0);
  return (
    <main className="picker">
      <div className="picker-ask">
        <h2>Who's at the counter?</h2>
        {state.problem && <p className="problem" role="alert">{state.problem.message}</p>}
        <ul className="people">
          {regulars.map((c) => (
            <li key={c.id}>
              <button onClick={() => choose(c)}>
                <strong>{c.name}</strong>
                <span>{c.usual_items.length ? `usually buys ${c.usual_items.slice(0, 2).map(saidName).join(", ")}` : "no orders yet"}</span>
              </button>
            </li>
          ))}
          {walkIn && (
            <li className="new">
              <button onClick={() => choose(walkIn)}><UserPlus size={28} aria-hidden /><strong>New customer</strong></button>
            </li>
          )}
        </ul>
      </div>
      <Shelf boards={[boardsOf(state.products).flat()]} focus={[]} lang={state.lang} decoration />
    </main>
  );
}
