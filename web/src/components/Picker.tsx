import { useState } from "react";
import { Users } from "lucide-react";
import { Pack } from "./Pack";
import type { Customer } from "../state/types";
import type { Shop } from "../state/useShop";
import { lookOf } from "../goods";
import { firstName, NOTES, words } from "../words";
import { AllCustomers } from "./AllCustomers";
import { Avatar } from "./Avatar";
import { Silk } from "./Silk";
import "./Picker.css";

const BACK = ["Dhara Kachi Ghani Mustard Oil", "Tata Tea Premium", "Maggi Noodles", "Mother Dairy Toned Milk", "Aashirvaad Whole Wheat Atta"];
const FRONT = ["Farm Eggs", "Britannia Good Day Cashew", "Lux Soap", "Modern White Bread"];
const CARDS = 7; // one row, the card for a new customer included
const KIND: Record<string, string> = { Dhara: "oil", Tata: "tea", Maggi: "noodles", Mother: "milk", Aashirvaad: "atta" };

/** Some of the goods, standing on the counter. */
const Display = () => (
  <div className="display" aria-hidden>
    {[BACK, FRONT].map((row, i) => <div key={i}>{row.map((label) => <Pack key={label} standing label={label} category={KIND[label.split(" ")[0]] ?? ""} />)}</div>)}
  </div>
);

/** The shop door: what this is, and who is here. One tap starts. */
export function Picker({ shop, choose }: { shop: Shop; choose: (c: Customer) => void }) {
  const { state } = shop;
  const t = words(state.lang);
  const [all, setAll] = useState(false);
  const people = state.customers.filter((c) => c.id); // the newest first
  const many = people.length + 1 > CARDS;
  const cards = many ? [...people.slice(0, CARDS - 2), ...state.customers.filter((c) => !c.id)] : state.customers;
  const kind = (label: string) => state.products.find((p) => p.label === label)?.category ?? "";
  return (
    <main className="door">
      <section className="welcome">
        <Silk mic="off" at={0.4} room={0.66} />
        <Display />
        <h2 lang={state.lang}>{t.headline.map((part) => <span key={part}>{part} </span>)}</h2>
        <p>{t.promise}</p>
      </section>
      <section className="who">
        <h3>Who's at the counter?</h3>
        {state.problem && <p className="wrong" role="alert">{state.problem.message}</p>}
        {!state.problem && state.voice.note && <p className="wrong" role="alert">{NOTES[state.voice.note]}</p>}
        <ul>
          {cards.map((c) => (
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
          {many && (
            <li>
              <button onClick={() => setAll(true)}>
                <span className="avatar everybody" aria-hidden><Users size={24} /></span>
                <strong>All customers</strong>
                <span className="usual">{people.length} names</span>
              </button>
            </li>
          )}
        </ul>
      </section>
      {all && <AllCustomers people={people} kind={kind} choose={choose} close={() => setAll(false)} />}
    </main>
  );
}
