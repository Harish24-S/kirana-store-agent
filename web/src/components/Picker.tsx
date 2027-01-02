import { Pack } from "./Pack";
import type { Customer } from "../state/types";
import type { Shop } from "../state/useShop";
import { lookOf } from "../goods";
import { firstName, NOTES, words } from "../words";
import { Avatar } from "./Avatar";
import { Garland } from "./Garland";
import "./Picker.css";

const BACK = ["Dhara Kachi Ghani Mustard Oil", "Tata Tea Premium", "Maggi Noodles", "Mother Dairy Toned Milk", "Aashirvaad Whole Wheat Atta"];
const FRONT = ["Farm Eggs", "Britannia Good Day Cashew", "Lux Soap", "Modern White Bread"];
const KIND: Record<string, string> = { Dhara: "oil", Tata: "tea", Maggi: "noodles", Mother: "milk", Aashirvaad: "atta" };

/** Some of the goods, standing on the counter. */
const Display = () => (
  <div className="display" aria-hidden>
    {[BACK, FRONT].map((row, i) => <div key={i}>{row.map((label) => <Pack key={label} label={label} category={KIND[label.split(" ")[0]] ?? ""} />)}</div>)}
  </div>
);

/** The shop door: what this is, and who is here. One tap starts. */
export function Picker({ shop, choose }: { shop: Shop; choose: (c: Customer) => void }) {
  const { state } = shop;
  const t = words(state.lang);
  const kind = (label: string) => state.products.find((p) => p.label === label)?.category ?? "";
  return (
    <main className="door">
      <section className="welcome">
        <Garland mic="off" drape={2.6} />
        <Display />
        <h2 lang={state.lang}>{t.headline.map((part) => <span key={part}>{part} </span>)}</h2>
        <p>{t.promise}</p>
      </section>
      <section className="who">
        <h3>Who's at the counter?</h3>
        {state.problem && <p className="wrong" role="alert">{state.problem.message}</p>}
        {!state.problem && state.voice.note && <p className="wrong" role="alert">{NOTES[state.voice.note]}</p>}
        <ul>
          {state.customers.map((c) => (
            <li key={c.id}>
              <button onClick={() => choose(c)}>
                <Avatar customer={c} />
                <strong><span className="sr-only">{c.id ? c.name : "New customer"}</span><span aria-hidden>{c.id ? firstName(c.name) : "New customer"}</span></strong>
                <span className="usual">
                  {c.usual_items.length > 0 && <span className="sr-only">usually buys {c.usual_items.map((i) => lookOf(i).name).join(", ")}</span>}
                  {c.usual_items.slice(0, 3).map((i) => <Pack key={i} label={i} category={kind(i)} />)}
                  {c.id === 0 && <span>First time here</span>}
                </span>
              </button>
            </li>
          ))}
        </ul>
      </section>
    </main>
  );
}
