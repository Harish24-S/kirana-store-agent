import { AnimatePresence, motion } from "motion/react";
import { type ReactNode, useState } from "react";
import type { Mic } from "../state/types";
import type { Shop } from "../state/useShop";
import type { Voice } from "../voice/useVoice";
import { AGENT, firstName, rupees, words } from "../words";
import { Dialog } from "./Dialog";
import { Face } from "./Face";
import { Garland } from "./Garland";
import "./Talk.css";

/** voice: where there is room for her face in a call. The latest line of the customer and the latest reply, under the garland. Everything before is behind "See all".
 *  children: on the store page, the example questions. */
export function Talk({ shop, mic, voice, children }: { shop: Shop; mic: Mic; voice?: Voice; children?: ReactNode }) {
  const { state, retry } = shop;
  const { customer, waiting, problem, bill } = state;
  const store = state.view === "store";
  const done = store ? null : state.done;
  const captions = store ? state.captions.slice(state.since) : state.captions;
  const [all, setAll] = useState(false);
  const [seen, setSeen] = useState(false); // her face is drawn
  const t = words(state.lang);

  const name = customer?.id ? firstName(customer.name) : "Customer";
  const at = captions.findLastIndex((c) => c.who === "customer");
  const said = state.voice.hearing || captions[at]?.text;
  const answer = captions.slice(at + 1).findLast((c) => c.who === "agent")?.text;
  const reply = problem || state.serverDown || !answer ? "" : state.replyStale ? (bill ? t.changed(rupees(bill.total)) : t.cancelled) : answer;
  const fresh = store && !said && !answer && !waiting && !problem && !state.serverDown;
  const script = state.lang === "hi" ? "hi-Latn" : "en";

  return (
    <section className={`talk${done ? " done" : ""}${seen ? " with-face" : ""}`} aria-label="Conversation">
      {voice?.face && <Face show={voice.showFace} drawn={setSeen} />}
      <Garland mic={mic} />
      {done && <Petals key={done.bill.bill_id} />}
      <div className="lines">
        {said && (
          <div className="before">
            <p className="from-customer" lang={/[\u0900-\u097f]/.test(said) ? "hi" : script} title={said}>{said}</p>
            {captions.length > 2 && <button onClick={() => setAll(true)}>See all</button>}
          </div>
        )}
        {fresh && <h2 className="reply" lang={script}>{t.askShop}</h2>}
        <div aria-live="polite">
          {reply && <motion.p key={reply} className={reply.length > 90 ? "reply long" : reply.length < 46 ? "reply short" : "reply"} lang={script} initial={{ opacity: 0, y: 8 }} animate={{ opacity: state.voice.cut ? 0.5 : 1, y: 0 }} transition={{ duration: state.voice.cut ? 0.08 : 0.22 }}>{reply}</motion.p>}
        </div>
        {state.serverDown ? (
          <p className="reply" role="status">{t.waking}</p>
        ) : problem ? (
          <div className="trouble" role="alert">
            <p className="reply">{problem.message}</p>
            {(problem.retry || problem.restart) && <button onClick={retry}>{problem.restart ? "Start again" : "Try again"}</button>}
          </div>
        ) : waiting ? (
          <p className="dots" role="status"><i /><i /><i />{waiting === "slow" && <span>Still checking, a little longer</span>}</p>
        ) : null}
      </div>
      {children}

      {all && (
        <Dialog title="The whole conversation" drawer close={() => setAll(false)}>
          <ol className="history">
            {captions.map((c, i) => <li key={c.id ?? i} className={c.who}><span>{c.who === "agent" ? AGENT : name}</span><p>{c.text}</p></li>)}
          </ol>
        </Dialog>
      )}
    </section>
  );
}

const PETALS = Array.from({ length: 26 }, (_, i) => ({ left: (i * 37 + 9) % 100, wait: (i % 9) * 0.07, turn: (i % 2 ? 1 : -1) * (140 + i * 9), drift: ((i * 53) % 60) - 30 }));

/** Once, when the order is confirmed: the garland drops its petals. */
function Petals() {
  return (
    <AnimatePresence>
      <div className="petals" aria-hidden>
        {PETALS.map((p, i) => (
          <motion.i key={i} style={{ left: `${p.left}%` }} initial={{ y: -20, x: 0, rotate: 0, opacity: 1 }}
            animate={{ y: 420, x: p.drift, rotate: p.turn, opacity: [1, 1, 0] }} transition={{ duration: 1.7 + (i % 5) * 0.18, delay: p.wait, ease: [0.3, 0.1, 0.7, 1] }} />
        ))}
      </div>
    </AnimatePresence>
  );
}
