import { Minus, Plus, Trash2 } from "lucide-react";
import { motion, useReducedMotion } from "motion/react";
import { useEffect, useState } from "react";
import { brandOf, labelOf, lookOf } from "../goods";
import type { Line, State } from "../state/types";
import { rupees, words } from "../words";
import { Flash } from "./Flash";
import { Pack } from "./Pack";
import "./BillRow.css";

interface Props {
  line: Line;
  state: State;
  /** Seconds before this line prints. Read once, when the line is new. */
  wait: number;
  done: boolean;
  busy: boolean;
  setQty: (product: number, change: 1 | -1) => void;
  remove: (product: number) => void;
}

export function BillRow({ line, state, wait, done, busy, setQty, remove }: Props) {
  const still = useReducedMotion();
  const [delay] = useState(wait);
  const swap = line.tag === "substitute" ? state.swaps[line.product_id] : undefined;
  // A swap first writes what was asked for, strikes it through, and then writes what came instead
  const [step, setStep] = useState<"asked" | "struck" | "real">(swap && !still && !done ? "asked" : "real");

  useEffect(() => {
    if (step === "real") return;
    const timer = setTimeout(() => setStep(step === "asked" ? "struck" : "real"), step === "asked" ? delay * 1000 + 450 : 650);
    return () => clearTimeout(timer);
  }, [step, delay]);

  const real = step === "real";
  const label = labelOf(line.name, state.products);
  const old = swap ? labelOf(swap.from_name, state.products) : "";
  const shown = real ? label : old;
  const category = state.products.find((p) => p.label === shown)?.category ?? "";
  const why = swap ? words(state.lang).because(brandOf(old)) : line.tag === "last_time" ? "Same as last time" : line.tag === "usual" ? "Usual" : line.note;
  return (
    <motion.li className={done ? "bill-row done" : "bill-row"} exit={{ height: 0, opacity: 0, transition: { duration: 0.18 } }}>
      <motion.div className={real ? "cells" : "cells not-real"} initial={{ opacity: 0, x: 18 }} animate={{ opacity: 1, x: 0 }} transition={{ duration: 0.24, delay, ease: "easeOut" }}>
        <span className={`thumb paint-${lookOf(shown, category).color}`}><Pack label={shown} category={category} /></span>
        <span className="what">
          {real ? <>{label}{why && <small className={swap ? "swapped" : undefined}>{why}</small>}</> : <span className={step === "struck" ? "struck cut" : "struck"}>{old}</span>}
        </span>
        {done ? <span className="times">{line.qty} × {rupees(line.unit_price)}</span> : (
          <span className="steps">
            {line.qty > 1
              ? <button aria-label={`One ${label} less`} disabled={busy} onClick={() => setQty(line.product_id, -1)}><Minus size={21} strokeWidth={2.6} aria-hidden /></button>
              : <button aria-label={`Remove ${label}`} disabled={busy} onClick={() => remove(line.product_id)}><Trash2 size={19} strokeWidth={2.2} aria-hidden /></button>}
            <span className="qty"><Flash value={line.qty} /></span>
            <button aria-label={`One ${label} more`} disabled={busy} onClick={() => setQty(line.product_id, 1)}><Plus size={21} strokeWidth={2.6} aria-hidden /></button>
          </span>
        )}
        <span className="amount"><Flash value={rupees(line.line_total)} /></span>
      </motion.div>
    </motion.li>
  );
}
