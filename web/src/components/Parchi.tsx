import { AnimatePresence, motion, useReducedMotion } from "motion/react";
import { useEffect, useRef } from "react";
import type { Shop } from "../state/useShop";
import type { Bill } from "../state/types";
import { CONFIRM_TEXT, rupees, today, words } from "../words";
import { Avatar } from "./Avatar";
import { BillRow } from "./BillRow";
import { Flash } from "./Flash";
import "./Parchi.css";

const PRINT_EVERY = 0.22; // seconds between two new lines

/** The paper bill: the open one, or the one that was just confirmed. */
export function Parchi({ shop }: { shop: Shop }) {
  const { state, send, cancelBill, nextCustomer } = shop;
  const { customer, done } = state;
  const bill = state.bill ?? done?.bill ?? null;
  const t = words(state.lang);
  const examples = customer?.type === "regular" ? t.examplesRegular : t.examplesNew;
  const count = bill?.lines.reduce((n, l) => n + l.qty, 0) ?? 0;
  const busy = !!state.waiting;
  return (
    <section className="bill" aria-label="Bill">
      <div className="paper">
        <header>
          <Avatar customer={customer!} />
          <div>
            <h2>{customer?.id ? customer.name : "New customer"}</h2>
            <p>{bill ? `Bill ${bill.bill_id}, ${today()}` : today()}</p>
          </div>
          {!bill && !busy && <button className="link" onClick={nextCustomer}>Change customer</button>}
        </header>
        {bill ? <Rows key={bill.bill_id} bill={bill} shop={shop} /> : (
          <div className="nothing">
            <h3>{t.emptyBill}</h3>
            <p>{t.tryThis}</p>
            <ul>
              {examples.map((example) => <li key={example}><button disabled={!state.session || busy} onClick={() => send(example)}>{example}</button></li>)}
            </ul>
          </div>
        )}
        {bill && (
          <div className="total">
            <span>{t.total}<small>{count} {count === 1 ? "item" : "items"}</small></span>
            <Flash value={rupees(bill.total)} />
          </div>
        )}
        {done && <Stamp corner={done.bill.lines.length > 4} />}
      </div>
      {state.bill ? (
        <div className="actions">
          <button className="ghost" disabled={busy} onClick={cancelBill}>Cancel bill</button>
          <button className="primary" disabled={busy} onClick={() => send(CONFIRM_TEXT)}>Confirm {rupees(state.bill.total)}</button>
        </div>
      ) : done && (
        <div className="actions"><button className="primary next" onClick={nextCustomer}>Next customer</button></div>
      )}
    </section>
  );
}

function Rows({ bill, shop }: { bill: Bill; shop: Shop }) {
  const { state, setQty, removeItem } = shop;
  const box = useRef<HTMLDivElement>(null);
  const printed = useRef(new Set<number>());
  const still = useReducedMotion();
  const fresh = bill.lines.filter((l) => !printed.current.has(l.product_id)).map((l) => l.product_id);

  useEffect(() => {
    const before = printed.current.size;
    const swap = bill.lines.some((l) => l.tag === "substitute" && !printed.current.has(l.product_id)); // takes longer to write
    printed.current = new Set(bill.lines.map((l) => l.product_id));
    if (bill.lines.length <= before) return;
    // Follow the printing down to the last line
    const timer = setTimeout(() => box.current?.scrollTo({ top: box.current.scrollHeight, behavior: still ? "auto" : "smooth" }),
      still ? 0 : (bill.lines.length - before) * PRINT_EVERY * 1000 + (swap ? 1200 : 0));
    return () => clearTimeout(timer);
  }, [bill.lines, still]);

  const many = bill.lines.length > 5;
  return (
    <div className="rows" ref={box} tabIndex={many ? 0 : undefined} aria-label={many ? "Items on the bill" : undefined} role={many ? "group" : undefined}>
      <ol>
        <AnimatePresence initial={true}>
          {bill.lines.map((line) => (
            <BillRow key={line.product_id} line={line} state={state} wait={still ? 0 : Math.max(fresh.indexOf(line.product_id), 0) * PRINT_EVERY}
              done={bill.status !== "draft"} busy={!!state.waiting} setQty={setQty} remove={removeItem} />
          ))}
        </AnimatePresence>
      </ol>
    </div>
  );
}

// A seal with a soft wavy edge
const SEAL = `M${Array.from({ length: 120 }, (_, i) => {
  const a = (i / 120) * Math.PI * 2;
  const r = 69 + 3 * Math.cos(a * 20);
  return `${(74 + r * Math.cos(a)).toFixed(1)} ${(74 + r * Math.sin(a)).toFixed(1)}`;
}).join("L")}Z`;

/** corner: on a long bill it goes up beside the name, so that it covers no item. */
function Stamp({ corner }: { corner: boolean }) {
  return (
    <motion.svg className={corner ? "stamp corner" : "stamp"} viewBox="0 0 148 148" role="img" aria-label="Pakka: the order is confirmed"
      initial={{ scale: 2.1, opacity: 0, rotate: 4 }} animate={{ scale: 1, opacity: 1, rotate: -12 }}
      transition={{ type: "spring", stiffness: 420, damping: 22, delay: 0.15 }}>
      <path d={SEAL} fill="var(--leaf)" />
      <circle cx="74" cy="74" r="56" fill="none" stroke="var(--paper)" strokeOpacity="0.5" strokeWidth="1.5" />
      <text x="74" y="80">पक्का</text>
      <path d="M61 99L71 108L89 90" fill="none" stroke="var(--paper)" strokeWidth="5.5" strokeLinecap="round" strokeLinejoin="round" />
    </motion.svg>
  );
}
