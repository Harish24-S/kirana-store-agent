import { useState } from "react";
import type { Shop } from "../state/useShop";
import { firstName, rupees, SHOP, words } from "../words";
import { Dialog } from "./Dialog";
import "./Stage.css";

/** The latest line of the customer and the latest reply. Everything before is behind "See all". */
export function Stage({ shop }: { shop: Shop }) {
  const { state, retry, nextCustomer } = shop;
  const { captions, customer, waiting, problem, bill } = state;
  const [all, setAll] = useState(false);
  const t = words(state.lang);

  const name = customer?.id ? firstName(customer.name) : "Customer";
  const at = captions.findLastIndex((c) => c.who === "customer");
  const said = captions[at]?.text;
  const answer = captions.slice(at + 1).findLast((c) => c.who === "agent")?.text;
  const reply = problem || state.serverDown || !answer ? "" : state.replyStale ? (bill ? t.changed(rupees(bill.total)) : t.cancelled) : answer;
  const script = state.lang === "hi" ? "hi-Latn" : "en";

  return (
    <section className="stage" aria-label="Conversation">
      <div className="top">
        <span className="who">{said ? `${name} says` : SHOP}</span>
        <div className="tools">
          {!bill && !state.done && !waiting && <button className="link" onClick={nextCustomer}>Change customer</button>}
          {captions.length > 2 && <button className="link" onClick={() => setAll(true)}>See all</button>}
        </div>
      </div>
      {said && <p className="caption from-customer" lang={script}>{said}</p>}
      <div aria-live="polite">{reply && <p className="caption reply" lang={script}>{reply}</p>}</div>

      {state.serverDown ? (
        <p className="writing caption" role="status">{t.waking}<i aria-hidden /></p>
      ) : problem ? (
        <div className="problem" role="alert">
          <p className="caption">{problem.message}</p>
          {(problem.retry || problem.restart) && <button className="again" onClick={retry}>{problem.restart ? "Start again" : "Try again"}</button>}
        </div>
      ) : waiting ? (
        <p className="writing" role="status">{waiting === "slow" && <span>Still checking, a little longer</span>}<i aria-hidden /></p>
      ) : null}

      {all && (
        <Dialog title="The whole conversation" drawer close={() => setAll(false)}>
          <ol className="history">
            {captions.map((c, i) => <li key={c.id ?? i} className={c.who}><span>{c.who === "agent" ? SHOP : name}</span><p>{c.text}</p></li>)}
          </ol>
        </Dialog>
      )}
    </section>
  );
}
