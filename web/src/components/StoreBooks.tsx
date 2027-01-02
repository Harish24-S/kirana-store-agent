import { type KeyboardEvent, useState } from "react";
import { labelOf } from "../goods";
import type { StockItem, Store } from "../state/types";
import type { Shop } from "../state/useShop";
import { rupees } from "../words";
import { Avatar } from "./Avatar";
import { How } from "./How";
import { Pack } from "./Pack";
import { daysLeft, Messages } from "./StorePage";
import "./StoreBooks.css";

const TABS = ["Products", "Customers", "Bills", "Reorders"] as const;

/** Everything else the shop's books hold, behind four plain tabs. */
export function StoreBooks({ shop, store }: { shop: Shop; store: Store }) {
  const [tab, setTab] = useState<(typeof TABS)[number]>("Products");
  const move = (e: KeyboardEvent<HTMLElement>) => {
    const by = { ArrowLeft: -1, ArrowRight: 1 }[e.key];
    if (!by) return;
    const next = (TABS.indexOf(tab) + by + TABS.length) % TABS.length;
    setTab(TABS[next]);
    (e.currentTarget.children[next] as HTMLElement).focus();
  };
  const Page = { Products, Customers, Bills, Reorders }[tab];
  return (
    <section className="books">
      <div role="tablist" aria-label="The shop's books" onKeyDown={move}>
        {TABS.map((t) => <button key={t} role="tab" id={`tab-${t}`} aria-selected={t === tab} aria-controls="book" tabIndex={t === tab ? 0 : -1} onClick={() => setTab(t)}>{t}</button>)}
      </div>
      <div role="tabpanel" id="book" aria-labelledby={`tab-${tab}`}><Page shop={shop} store={store} /></div>
    </section>
  );
}

type Props = { shop: Shop; store: Store };
const STATUS = { out: "Out of stock", low: "Low", fast: "Selling fast", ok: "In stock" } as const;

/** "Today 11:04" or "1 Jan 18:20" */
function when(time: string, now: string): string {
  const at = new Date(time.replace(" ", "T"));
  const clock = at.toLocaleTimeString("en-IN", { hour: "numeric", minute: "2-digit" });
  return `${time.slice(0, 10) === now.slice(0, 10) ? "Today" : at.toLocaleDateString("en-IN", { day: "numeric", month: "short" })} ${clock}`;
}

function Products({ shop, store: { categories, top_week, inventory } }: Props) {
  const { products } = shop.state;
  const most = Math.max(1, ...categories.map((c) => c.amount));
  return (
    <>
      <div className="pair">
        <div>
          <h3>Sales by category, last 30 days</h3>
          <ul className="shares">
            {categories.map((c) => (
              <li key={c.category}><span>{c.category[0].toUpperCase() + c.category.slice(1)}</span><svg aria-hidden><rect width={`${(c.amount / most) * 100}%`} height="14" rx="4" /></svg><b>{rupees(c.amount)}</b></li>
            ))}
          </ul>
        </div>
        <div>
          <h3>Top 5 this week</h3>
          <ul className="list">
            {top_week.map((p) => (
              <li key={p.product_id}>
                <Pack label={labelOf(p.name, products)} category={p.category} size={46} />
                <p className="what"><b>{p.name}</b><span>{rupees(p.amount)}</span></p>
                <p className="times">{p.qty} sold</p>
              </li>
            ))}
          </ul>
        </div>
      </div>
      <div className="over">
        <h3>All {inventory.products.length} products</h3>
        <How of="products" />
      </div>
      <p className="sum"><b>{rupees(inventory.value)}</b> of stock on the shelf. {inventory.out} out of stock, {inventory.low} low, {inventory.ok} fine.</p>
      <ul className="list stocks">
        {inventory.products.map((p) => (
          <li key={p.product_id}>
            <Pack label={labelOf(p.name, products)} category={p.category} size={40} />
            <p className="what"><b>{p.name}</b><span>{p.supplier}, reorder at {p.reorder_level}</span></p>
            <p className="price">{rupees(p.price)}</p>
            <p className="left"><b>{p.stock} left</b><span>{sells(p)}</span></p>
            <p className={`status ${p.status}`}><span>{STATUS[p.status]}</span></p>
          </li>
        ))}
      </ul>
    </>
  );
}
const sells = (p: StockItem) => (p.average_per_day ? `${Math.round(p.average_per_day * 10) / 10 || "under 0.1"} a day${p.stock ? `, for ${daysLeft(p).toLowerCase().replace(" left", "")}` : ""}` : "none sold lately");

function Customers({ store: { customers, at } }: Props) {
  return (
    <>
      <div className="over"><h3>{customers.length} customers</h3><How of="customers" /></div>
      <ul className="list people">
        {customers.map((c) => (
          <li key={c.customer_id}>
            <Avatar customer={{ id: c.customer_id, name: c.name }} />
            <p className="what"><b>{c.name}</b><span>{c.usual_items.map((i) => i.name).join(", ")}</span></p>
            <p className="visits"><b>{c.visits} {c.visits === 1 ? "visit" : "visits"}</b><span>last {when(c.last_visit, at).replace("Today", "today")}</span></p>
            <p className="spend">{rupees(c.spend)}</p>
          </li>
        ))}
      </ul>
    </>
  );
}

function Bills({ store: { bills, at } }: Props) {
  const [open, setOpen] = useState(0);
  return (
    <>
      <h3>Latest {bills.length} bills</h3>
      <ul className="bills">
        {bills.map((b) => (
          <li key={b.bill_id}>
            <button aria-expanded={open === b.bill_id} onClick={() => setOpen(open === b.bill_id ? 0 : b.bill_id)}>
              <span className="no">Bill {b.bill_id}</span>
              <b>{b.customer ?? "New customer"}{b.status === "draft" && <em>Still open</em>}</b>
              <span className="at">{when(b.created_at, at)}</span>
              <strong>{rupees(b.total)}</strong>
            </button>
            {open === b.bill_id && <ul>{b.lines.map((l) => <li key={l.product_id}><span>{l.qty} x {l.name}</span><span>{rupees(l.amount)}</span></li>)}</ul>}
          </li>
        ))}
      </ul>
    </>
  );
}

function Reorders({ shop, store: { reorders, at } }: Props) {
  const sent = reorders.drafts.filter((d) => d.status === "sent");
  return (
    <>
      <h3>Still to send</h3>
      <Messages shop={shop} drafts={reorders.drafts.filter((d) => d.status === "draft")} none="Nothing is waiting." />
      <h3>Sent</h3>
      <Messages shop={shop} drafts={sent.map((d) => ({ ...d, supplier: `${d.supplier}, written ${when(d.created_at, at)}` }))} none="Nothing has been marked as sent yet." />
    </>
  );
}
