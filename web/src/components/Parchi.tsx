import { AnimatePresence, motion, useReducedMotion } from "motion/react";
import { useEffect, useRef } from "react";
import type { Shop } from "../state/useShop";
import type { Bill } from "../state/types";
import { rupees, SHOP, today, words } from "../words";
import { BillRow } from "./BillRow";
import { Flash } from "./Flash";
import "./Parchi.css";

const PRINT_EVERY = 0.22; // seconds between two new lines

/** The paper bill: the open one, or the one that was just confirmed. */
export function Parchi({ shop }: { shop: Shop }) {
  const { state, send } = shop;
  const bill = state.bill ?? state.done?.bill ?? null;
  const t = words(state.lang);
  const example = state.customer?.type === "regular" ? t.exampleRegular : t.exampleNew;
  const count = bill?.lines.reduce((n, l) => n + l.qty, 0) ?? 0;
  return (
    <section className="parchi" aria-label="Bill">
      <div className="sheet">
        <header>
          <h2>{SHOP}</h2>
          <p className="facts">
            <strong>{state.customer?.id ? state.customer.name : "New customer"}</strong>
            {bill && <span>Bill no. {bill.bill_id}</span>}
            <span>{today()}</span>
          </p>
        </header>
        {bill ? <Rows key={bill.bill_id} bill={bill} shop={shop} /> : <div className="rows"><Blank /></div>}
        {!bill && (
          <div className="nothing">
            <h3>{t.emptyBill}</h3>
            <p>{t.tryThis}</p>
            <button className="link" disabled={!state.session || !!state.waiting} onClick={() => send(example)}>{example}</button>
          </div>
        )}
        {bill && (
          <div className="total">
            <span>{count} {count === 1 ? "item" : "items"}</span>
            <Flash value={rupees(bill.total)} />
          </div>
        )}
        {state.done && <Stamp />}
      </div>
      <svg className="torn" aria-hidden>
        <pattern id="torn" width="14" height="10" patternUnits="userSpaceOnUse"><path d="M0 0H14L7 10Z" fill="var(--paper)" /></pattern>
        <rect width="100%" height="10" fill="url(#torn)" />
      </svg>
    </section>
  );
}

const Blank = () => <div className="blank" aria-hidden>{Array.from({ length: 16 }, (_, i) => <i key={i} />)}</div>;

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

  useEffect(() => {
    if (bill.status !== "draft") box.current?.scrollTo({ top: box.current.scrollHeight });
  }, [bill.status]);

  return (
    <div className={bill.status === "draft" ? "rows" : "rows done"} ref={box} tabIndex={bill.lines.length > 5 ? 0 : undefined} aria-label={bill.lines.length > 5 ? "Items on the bill" : undefined} role={bill.lines.length > 5 ? "group" : undefined}>
      <ol>
        <AnimatePresence initial={true}>
          {bill.lines.map((line, i) => (
            <BillRow key={line.product_id} line={line} number={i + 1} state={state} wait={still ? 0 : Math.max(fresh.indexOf(line.product_id), 0) * PRINT_EVERY}
              done={bill.status !== "draft"} busy={!!state.waiting} setQty={setQty} remove={removeItem} />
          ))}
        </AnimatePresence>
      </ol>
      <Blank />
    </div>
  );
}

function Stamp() {
  return (
    <motion.svg className="stamp" viewBox="0 0 148 148" role="img" aria-label="Pakka: the order is confirmed"
      initial={{ scale: 1.9, opacity: 0, rotate: -4 }} animate={{ scale: 1, opacity: 0.92, rotate: -13 }}
      transition={{ type: "spring", stiffness: 420, damping: 24 }}>
      <circle cx="74" cy="74" r="69" fill="none" stroke="var(--shelf)" strokeWidth="6" />
      <circle cx="74" cy="74" r="59" fill="none" stroke="var(--shelf)" strokeWidth="2" />
      <path d="M58 44L70 55L92 32" fill="none" stroke="var(--shelf)" strokeWidth="6" />
      <text x="74" y="87">PAKKA</text>
      <path d="M44 99H104" stroke="var(--shelf)" strokeWidth="3" />
    </motion.svg>
  );
}
