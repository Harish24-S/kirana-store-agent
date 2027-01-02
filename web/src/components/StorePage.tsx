import { useEffect, useRef, useState } from "react";
import { labelOf } from "../goods";
import type { Draft, Figure, Mic, StockItem, Store } from "../state/types";
import type { Shop } from "../state/useShop";
import type { Voice } from "../voice/useVoice";
import { rupees, words } from "../words";
import { Avatar } from "./Avatar";
import { Bars } from "./Bars";
import { Composer } from "./Composer";
import { Flash } from "./Flash";
import { How } from "./How";
import { Message } from "./Message";
import { Pack } from "./Pack";
import { StoreBooks } from "./StoreBooks";
import { Talk } from "./Talk";
import "./StorePage.css";

/** Where the answer to a question is on the page. */
const PLACE: Record<string, string> = { sales: "sales", low_stock: "order", reorders: "messages", due_today: "due", missed: "lost", requests: "lost" };
const MARKED = 2000;

/** The owner's side: the same agent on the left, the shop's numbers beside her. Everything works without the voice. */
export function StorePage({ shop, mic, voice }: { shop: Shop; mic: Mic; voice: Voice }) {
  const { state, send, readStore } = shop;
  const { store, asked } = state;
  const [marked, setMarked] = useState("");
  const [failed, setFailed] = useState(false);
  const numbers = useRef<HTMLDivElement>(null);
  const here = store !== null;

  useEffect(() => {
    if (!asked || !here) return;
    const place = PLACE[asked.kind] ?? "sales";
    const still = matchMedia("(prefers-reduced-motion: reduce)").matches;
    numbers.current?.querySelector(`[data-place="${place}"]`)?.scrollIntoView({ block: "start", behavior: still ? "auto" : "smooth" });
    setMarked(place);
    const timer = setTimeout(() => setMarked(""), MARKED);
    return () => clearTimeout(timer);
  }, [asked, here]);

  useEffect(() => { // no numbers at all after a while: say so
    if (here) return setFailed(false);
    const timer = setTimeout(() => setFailed(true), 4000);
    return () => clearTimeout(timer);
  }, [here]);

  const place = (name: string) => ({ "data-place": name, className: marked === name ? `${name} marked` : name });
  return (
    <main className="store">
      <div className="stage">
        <Talk shop={shop} mic={mic}>
          <ul className="asks">
            {words(state.lang).examplesOwner.map((q) => <li key={q}><button disabled={!!state.waiting || state.serverDown} onClick={() => send(q)}>{q}</button></li>)}
          </ul>
        </Talk>
        <Composer shop={shop} mic={mic} voice={voice} onMic={voice.onMic} />
      </div>
      <div className="numbers" ref={numbers} aria-busy={!here}>
        {store ? (
          <>
            <Sales store={store} {...place("sales")} />
            <ToOrder shop={shop} items={store.outlook.items} {...place("order")} />
            <section {...place("messages")}>
              <h2>Reorder messages</h2>
              <Messages shop={shop} drafts={store.reorders.drafts.filter((d) => d.status === "draft")} none="No message is waiting. She writes one when an order brings a product down to its reorder level." />
            </section>
            <div className="pair">
              <Due shop={shop} due={store.due} {...place("due")} />
              <Lost shop={shop} store={store} {...place("lost")} />
            </div>
            <StoreBooks shop={shop} store={store} />
          </>
        ) : failed ? (
          <div className="no-numbers" role="alert"><p>The numbers did not load.</p><button className="primary" onClick={() => void readStore()}>Try again</button></div>
        ) : null}
      </div>
    </main>
  );
}

type Place = { "data-place": string; className: string };

/** "12% more than yesterday by now" */
function Change({ percent }: { percent: number | null }) {
  const text = percent === null ? "Nothing to compare yet" : percent === 0 ? "Same as yesterday by now" : `${Math.abs(percent)}% ${percent > 0 ? "more" : "less"} than yesterday by now`;
  return <p className={percent ? (percent > 0 ? "change up" : "change down") : "change"}>{text}</p>;
}

function Sales({ store: { sales, daily }, ...place }: { store: Store } & Place) {
  const small: [Figure, string, string | number][] = [["bills", "bills today", sales.bills], ["average_bill", "average bill", rupees(sales.average_bill)], ["items_sold", "items sold", sales.items_sold]];
  return (
    <section {...place}>
      <div className="figure">
        <h2>Today's sales</h2>
        <p className="huge"><Flash value={rupees(sales.total)} /></p>
        <Change percent={sales.change_percent.total} />
        <How of="total" />
      </div>
      <div className="chart">
        <div className="over"><h3>Last 14 days</h3><How of="daily" /></div>
        <Bars days={daily} height={innerHeight < 800 || innerWidth <= 900 ? 190 : 230} />
      </div>
      <ul className="small">
        {small.map(([key, name, value]) => (
          <li key={key}><p><Flash value={value} /> {name}</p><Change percent={sales.change_percent[key]} /><How of={key} /></li>
        ))}
      </ul>
    </section>
  );
}

export function daysLeft(p: StockItem): string {
  if (p.status === "out") return "Out of stock";
  if (p.days_left === null) return "None sold lately";
  if (p.days_left < 1) return "Less than a day";
  const days = p.days_left < 10 ? Math.round(p.days_left * 10) / 10 : Math.round(p.days_left);
  return `${days} ${days === 1 ? "day" : "days"} left`;
}

function ToOrder({ shop, items, ...place }: { shop: Shop; items: StockItem[] } & Place) {
  return (
    <section {...place}>
      <div className="over"><h2>Order these today</h2><How of="order" /></div>
      {items.length === 0 && <p className="none">Nothing is running out.</p>}
      <ul className="list">
        {items.map((p) => (
          <li key={p.product_id}>
            <Pack label={labelOf(p.name, shop.state.products)} category={p.category} size={46} />
            <p className="what"><b>{p.name}</b><span>{p.stock} in stock, reorder at {p.reorder_level}</span></p>
            <p className={p.status === "out" ? "days gone" : "days"}><b>{daysLeft(p)}</b></p>
            <p className="from">{p.supplier}</p>
          </li>
        ))}
      </ul>
    </section>
  );
}

export function Messages({ shop, drafts, none }: { shop: Shop; drafts: Draft[]; none: string }) {
  const [busy, setBusy] = useState(0);
  const [wrong, setWrong] = useState("");
  const mark = async (id: number) => {
    setBusy(id);
    setWrong(await shop.markSent(id) ?? "");
    setBusy(0);
  };
  if (!drafts.length) return <p className="none">{none}</p>;
  return (
    <>
      {wrong && <p className="wrong" role="alert">{wrong}</p>}
      <ul className="bubbles">
        {drafts.map((d) => (
          <li key={d.draft_id} className="message">
            {d.status === "sent" ? <Message reorder={d} /> : (
              <>
                <Message reorder={d}>Open in WhatsApp</Message>
                <button disabled={busy !== 0} onClick={() => void mark(d.draft_id)}>{busy === d.draft_id ? "One moment" : "Mark as sent"}</button>
              </>
            )}
          </li>
        ))}
      </ul>
    </>
  );
}

function Due({ shop, due, ...place }: { shop: Shop; due: Store["due"] } & Place) {
  return (
    <section {...place}>
      <div className="over"><h2>Customers due today</h2><How of="due" /></div>
      {due.customers.length === 0 && <p className="none">Nobody usually comes on a {due.weekday}.</p>}
      <ul className="list">
        {due.customers.map((c) => {
          const item = c.usual_items.find((i) => i.product_id === c.usual.product_id);
          return (
            <li key={c.customer_id}>
              <Avatar customer={{ id: c.customer_id, name: c.name }} />
              <p className="what"><b>{c.name}</b><span>{c.usual.qty} {c.usual.name}, every {due.weekday}</span></p>
              <Pack label={labelOf(c.usual.name, shop.state.products)} category={item?.category ?? shop.state.products.find((p) => p.id === c.usual.product_id)?.category ?? ""} size={46} />
            </li>
          );
        })}
      </ul>
    </section>
  );
}

const times = (n: number) => `${n} ${n === 1 ? "time" : "times"}`;

function Lost({ shop, store: { missed, requests }, ...place }: { shop: Shop; store: Store } & Place) {
  const { products } = shop.state;
  return (
    <section {...place}>
      <div className="over"><h2>Lost sales this week</h2><How of="missed" /></div>
      <h3>Out of stock when asked{missed.requests > 0 && <b>{rupees(missed.value)}</b>}</h3>
      {missed.products.length === 0 && <p className="none">Nobody asked for an empty product.</p>}
      <ul className="list">
        {missed.products.map((p) => (
          <li key={p.product_id}>
            <Pack label={labelOf(p.name, products)} category={p.category} size={46} />
            <p className="what"><b>{p.name}</b><span>{rupees(p.value)}</span></p>
            <p className="times">{times(p.times)}</p>
          </li>
        ))}
      </ul>
      {missed.substitutes.length > 0 && <p className="instead">Taken instead: {missed.substitutes.map((p) => `${p.name}, ${times(p.times)}`).join("; ")}</p>}
      <h3>Customers asked for</h3>
      {requests.items.length === 0 && <p className="none">Nothing new this week.</p>}
      <ul className="wishes">
        {requests.items.map((r) => <li key={r.name}><b>{r.name[0].toUpperCase() + r.name.slice(1)}</b><span>{times(r.times)}</span></li>)}
      </ul>
    </section>
  );
}
