import { AnimatePresence, motion, useReducedMotion } from "motion/react";
import { useEffect, useRef, useState } from "react";
import type { State } from "../state/types";
import { AGENT } from "../words";
import "./Pointer.css";

interface Stop {
  /** Where to go. Looked up when she gets there: the shelf may have moved meanwhile. */
  find: string;
  /** She puts something on the bill. */
  press?: boolean;
  /** A whole part of the menu: bring it into sight and draw a line around it. */
  part?: boolean;
  stay: number;
}
interface At {
  x: number;
  y: number;
  press: boolean;
  part: { left: number; top: number; width: number; height: number } | null;
}
const wait = (ms: number) => new Promise((r) => setTimeout(r, ms));

/** Her own cursor: it goes where her hands would, to each item she fetches, through the menu, to the total, to the number she reads out.
 *  Driven only by the screen actions. It never takes a click, and it leaves when the customer talks or touches the page. */
export function Pointer({ state }: { state: State }) {
  const still = useReducedMotion();
  const [at, setAt] = useState<At | null>(null);
  const run = useRef(0);
  const been = useRef(new Set<string>());

  const stop = () => {
    run.current++;
    setAt(null);
  };
  const walk = async (stops: Stop[], first: number) => {
    const mine = ++run.current;
    const over = () => mine !== run.current;
    await wait(first);
    for (const s of stops) {
      if (over()) return;
      const el = document.querySelector<HTMLElement>(s.find);
      if (!el) continue;
      const box = el.closest<HTMLElement>(".catalog");
      let left = 0; // what is still to scroll: measure where it will be, not where it is now
      if (s.part && box) {
        const goal = Math.min(box.scrollHeight - box.clientHeight, Math.max(0, box.scrollTop + el.getBoundingClientRect().top - box.getBoundingClientRect().top - 6));
        left = goal - box.scrollTop;
        box.scrollTo({ top: goal, behavior: "smooth" });
      }
      const now = el.getBoundingClientRect();
      const r = new DOMRect(now.x, now.y - left, now.width, now.height);
      if (!r.width || r.bottom < 0 || r.top > innerHeight) continue;
      const to = s.part ? { x: r.left + Math.min(150, r.width / 2), y: r.top + 12 } : { x: r.left + r.width * 0.6, y: r.top + r.height * 0.62 };
      const height = Math.min(r.height, (box?.getBoundingClientRect().bottom ?? innerHeight) - r.top - 4);
      const part = s.part ? { left: r.left - 5, top: r.top - 5, width: r.width + 10, height: height + 8 } : null;
      setAt({ ...to, press: false, part });
      await wait(430);
      if (over()) return;
      if (s.press) setAt({ ...to, press: true, part: null });
      await wait(s.stay);
    }
    if (!over()) setAt(null);
  };

  // What she fetched. Several come at once, so wait for the last of them
  const fetched = state.focus.filter((f) => f.state !== "removed").map((f) => `${f.product_id}:${f.state}`).join();
  useEffect(() => {
    if (!fetched) return been.current.clear();
    const timer = setTimeout(() => {
      const fresh = state.focus.filter((f) => f.state !== "removed" && !been.current.has(`${f.product_id}:${f.state}`));
      if (!fresh.length) return;
      for (const f of fresh) been.current.add(`${f.product_id}:${f.state}`);
      const stops: Stop[] = fresh.slice(0, 6).map((f) => ({ find: `[data-product="${f.product_id}"]`, press: f.state !== "out_of_stock", stay: 330 }));
      void walk(state.bill ? [...stops, { find: ".bill .total", stay: 1500 }] : [...stops.map((s) => ({ ...s, press: false })), { ...stops.at(-1)!, press: false, stay: 900 }], 480);
    }, 110);
    return () => clearTimeout(timer);
  }, [fetched, !!state.bill]);

  // "kya kya milta hai": through the whole menu while she says what there is
  const shown = state.menu?.category === null ? state.menu.shown : undefined;
  useEffect(() => {
    if (!shown) return;
    const parts = document.querySelectorAll(".catalog section").length;
    const stops: Stop[] = Array.from({ length: parts }, (_, i) => ({ find: `.catalog section:nth-of-type(${i + 1})`, part: true, stay: 330 }));
    void walk([...stops, { find: ".catalog section:nth-of-type(1)", part: true, stay: 700 }], 420);
  }, [shown]);

  // The number she reads out on the store page
  const asked = state.asked?.id ?? state.asked?.kind;
  useEffect(() => {
    if (asked && state.view === "store") void walk([{ find: ".numbers section.marked h2, .numbers section.marked", stay: 1500 }], 700);
  }, [asked, state.view]);

  // The customer's turn
  const cut = state.voice.cut;
  useEffect(() => { if (cut) stop(); }, [cut]);
  useEffect(() => { stop(); been.current.clear(); }, [state.customer?.id]);
  useEffect(() => {
    addEventListener("pointerdown", stop);
    addEventListener("wheel", stop, { passive: true });
    return () => {
      run.current++;
      removeEventListener("pointerdown", stop);
      removeEventListener("wheel", stop);
    };
  }, []);

  if (still) return null;
  const from = document.querySelector(".mic")?.getBoundingClientRect();
  const start = from ? { x: from.left + from.width / 2, y: from.top + from.height / 2 } : { x: innerWidth / 2, y: innerHeight / 2 };
  return (
    <div className="pointer-layer" aria-hidden>
      <AnimatePresence>
        {at?.part && <motion.i key="part" className="part" initial={{ opacity: 0, ...at.part }} animate={{ opacity: 1, ...at.part }} exit={{ opacity: 0 }} transition={{ type: "spring", stiffness: 260, damping: 30 }} />}
        {at && (
          <motion.div key="pointer" className="pointer" initial={{ ...start, opacity: 0, scale: 0.6 }} animate={{ x: at.x, y: at.y, opacity: 1, scale: at.press ? 0.86 : 1 }}
            exit={{ opacity: 0, scale: 0.8, transition: { duration: 0.25 } }} transition={{ x: { type: "spring", stiffness: 190, damping: 25 }, y: { type: "spring", stiffness: 190, damping: 25 }, default: { duration: 0.15 } }}>
            {at.press && <i className="tap" />}
            <svg viewBox="0 0 30 34" width="38" height="43"><path d="M3 2.5 26 17.4 15.6 19.4 21 30 16 32.4 10.9 21.6 3.6 28.8Z" fill="var(--marigold)" stroke="var(--ink)" strokeWidth="2.4" strokeLinejoin="round" /></svg>
            <span>{AGENT}</span>
          </motion.div>
        )}
      </AnimatePresence>
    </div>
  );
}
