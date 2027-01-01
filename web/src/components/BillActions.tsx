import { Check } from "lucide-react";
import { labelOf, shortName } from "../goods";
import type { Shop } from "../state/useShop";
import { CONFIRM_TEXT, firstName, rupees } from "../words";
import "./BillActions.css";

/** Under the bill: confirm or cancel, and after that what the order changed. */
export function BillActions({ shop }: { shop: Shop }) {
  const { state, send, cancelBill, nextCustomer } = shop;
  const { bill, done, customer, products } = state;
  const busy = !!state.waiting;
  if (bill) {
    return (
      <div className="bill-actions">
        <button className="primary" disabled={busy} onClick={() => send(CONFIRM_TEXT)}>Confirm {rupees(bill.total)}</button>
        <button className="quiet" disabled={busy} onClick={cancelBill}>Cancel bill</button>
      </div>
    );
  }
  if (!done) return null;
  const messages = done.reorders.length;
  const left = done.stock.slice(0, 3).map((s) => `${shortName(labelOf(s.name, products))} ${s.stock}`).join(", ");
  const more = done.stock.length - 3;
  return (
    <div className="happened">
      <div>
        <h3>What just happened</h3>
        <ul>
          <li><Check size={20} aria-hidden /><span>Stock updated. Left now: {left}{more > 0 ? ` and ${more} more` : ""}</span></li>
          <li><Check size={20} aria-hidden /><span>{customer?.id ? `Saved to ${firstName(customer.name)}'s history` : "Saved as a new customer's order"}</span></li>
          {messages > 0 && (
            <li>
              <Check size={20} aria-hidden />
              <span>{messages} reorder {messages === 1 ? "message" : "messages"} ready:{done.reorders.map((r, i) => (
                <span key={r.draft_id}>{i > 0 && ","} <a href={r.wa_link} target="_blank" rel="noopener noreferrer">{r.supplier}</a></span>
              ))}</span>
            </li>
          )}
        </ul>
      </div>
      <button className="primary" onClick={nextCustomer}>Next customer</button>
    </div>
  );
}
