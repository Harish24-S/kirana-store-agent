import { Minus, Plus, X } from "lucide-react";
import { motion, useReducedMotion } from "motion/react";
import { useEffect, useState } from "react";
import { labelOf, shortName } from "../goods";
import type { Line, State } from "../state/types";
import { rupees, words } from "../words";
import { Flash } from "./Flash";
import "./BillRow.css";

interface Props {
  line: Line;
  number: number;
  state: State;
  /** Seconds before this line prints. Read once, when the line is new. */
  wait: number;
  done: boolean;
  busy: boolean;
  setQty: (product: number, change: 1 | -1) => void;
  remove: (product: number) => void;
}

export function BillRow({ line, number, state, wait, done, busy, setQty, remove }: Props) {
  const still = useReducedMotion();
  const [delay] = useState(wait);
  const label = labelOf(line.name, state.products);
  const swap = line.tag === "substitute" ? state.swaps[line.product_id] : undefined;
  // A swap first writes what was asked for, strikes it through, and then writes what came instead
  const [step, setStep] = useState<"asked" | "struck" | "real">(swap && !still && !done ? "asked" : "real");

  useEffect(() => {
    if (step === "real") return;
    const timer = setTimeout(() => setStep(step === "asked" ? "struck" : "real"), step === "asked" ? delay * 1000 + 450 : 650);
    return () => clearTimeout(timer);
  }, [step, delay]);

  const old = swap ? labelOf(swap.from_name, state.products) : "";
  const why = swap ? words(state.lang).because(shortName(old)) : line.tag === "last_time" ? "last time" : line.tag === "usual" ? "usual" : line.note;
  const real = step === "real";
  return (
    <motion.li className={done ? "bill-row done" : "bill-row"} exit={{ height: 0, opacity: 0, transition: { duration: 0.18 } }}>
      <motion.div className="cells" initial={{ clipPath: "inset(0 100% 0 0)", opacity: 0 }} animate={{ clipPath: "inset(0 0% 0 0)", opacity: 1 }}
        transition={{ duration: 0.28, delay, ease: "linear", opacity: { duration: 0.01, delay } }}>
        <span className="number" aria-hidden>{number}</span>
        <span className="what">
          {real ? <>{label} <span className="small">{why}</span></> : <span className={step === "struck" ? "struck cut" : "struck"}>{old}</span>}
        </span>
        {done ? (
          <span className="qty">{line.qty} × {rupees(line.unit_price)}</span>
        ) : (
          <span className="steps" style={{ visibility: real ? "visible" : "hidden" }}>
            <button aria-label={`One ${label} less`} disabled={busy || line.qty <= 1} onClick={() => setQty(line.product_id, -1)}><Minus size={22} strokeWidth={2.5} aria-hidden /></button>
            <span className="qty"><Flash value={line.qty} /></span>
            <button aria-label={`One ${label} more`} disabled={busy} onClick={() => setQty(line.product_id, 1)}><Plus size={22} strokeWidth={2.5} aria-hidden /></button>
          </span>
        )}
        <span className="amount" style={{ visibility: real ? "visible" : "hidden" }}><Flash value={rupees(line.line_total)} /></span>
        {!done && <button className="remove" style={{ visibility: real ? "visible" : "hidden" }} aria-label={`Remove ${label}`} disabled={busy} onClick={() => remove(line.product_id)}><X size={20} aria-hidden /></button>}
      </motion.div>
    </motion.li>
  );
}
