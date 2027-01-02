import { Check, MessageCircle } from "lucide-react";
import { motion } from "motion/react";
import { labelOf, shortName } from "../goods";
import type { Shop } from "../state/useShop";
import { firstName } from "../words";
import { NameField } from "./NameField";
import { Pack } from "./Pack";
import "./Happened.css";

const FEW = 5; // left on the shelf

/** After a confirmed order: what she did behind the counter. */
export function Happened({ shop }: { shop: Shop }) {
  const { done, customer, products, naming } = shop.state;
  if (!done) return null;
  const messages = done.reorders.length;
  const low = new Set(done.low.map((s) => s.product_id));
  return (
    <section className="happened" aria-label="What just happened">
      <div className="head">
        <h2>What just happened</h2>
        <p><Check size={20} strokeWidth={3} aria-hidden />{customer?.id ? `Saved to ${firstName(customer.name)}'s history` : "Saved as a new customer's order"}</p>
      </div>
      {naming && <NameField shop={shop} step={naming} />}
      <div className="results">
        <div className="stock">
          <h3>Stock updated</h3>
          <ul>
            {done.stock.map((s) => {
              const label = labelOf(s.name, products);
              return (
                <li key={s.product_id} className={low.has(s.product_id) || s.stock < FEW ? "low" : undefined}>
                  <Pack label={label} category={products.find((p) => p.id === s.product_id)?.category ?? ""} size={34} />
                  <span>{shortName(label)}</span><b>{s.stock} left</b>
                </li>
              );
            })}
          </ul>
        </div>
        {messages > 0 && (
          <div className="reorders">
            <h3>{messages} reorder {messages === 1 ? "message" : "messages"} ready</h3>
            <ul>
              {done.reorders.map((r, i) => (
                <motion.li key={r.draft_id} initial={{ opacity: 0, y: 24 }} animate={{ opacity: 1, y: 0 }} transition={{ delay: 0.5 + i * 0.25, type: "spring", stiffness: 300, damping: 28 }}>
                  <strong>{r.supplier}</strong>
                  <p>{r.message}</p>
                  <a href={r.wa_link} target="_blank" rel="noopener noreferrer"><MessageCircle size={20} aria-hidden /><b><span>Send on </span>WhatsApp</b></a>
                </motion.li>
              ))}
            </ul>
          </div>
        )}
      </div>
    </section>
  );
}
