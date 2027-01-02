import { Plus } from "lucide-react";
import { motion } from "motion/react";
import { useEffect, useRef, useState } from "react";
import { GROUPS, lookOf, shelfOrder } from "../goods";
import type { FocusState, Product } from "../state/types";
import type { Shop } from "../state/useShop";
import { rupees, words } from "../words";
import { Pack } from "./Pack";
import "./Shelf.css";

/** Everything the shop sells. A tap adds it. What she fetches for the customer comes to the front. */
export function Shelf({ shop }: { shop: Shop }) {
  const { state, add } = shop;
  const [group, setGroup] = useState("All");
  const row = useRef<HTMLUListElement>(null);
  const fetched = state.focus.filter((f) => f.state !== "removed").map((f) => f.product_id);
  const key = fetched.join();
  const shown = fetched.length ? "All" : group;
  const of = GROUPS.find((g) => g.name === shown)?.of;
  const products = shelfOrder(state.products.filter((p) => !of || of.includes(p.category)), state.customer?.usual_items ?? [], fetched);

  useEffect(() => {
    row.current?.scrollTo({ left: 0, behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" });
  }, [key, group]);

  const choose = (name: string) => {
    setGroup(name);
    if (state.focus.length) shop.dispatch({ page: "put_back" });
  };
  return (
    <section className="shelf" aria-label="On the shelf">
      <div className="groups" role="group" aria-label="Show">
        {["All", ...GROUPS.map((g) => g.name)].map((name) => (
          <button key={name} aria-pressed={name === shown} onClick={() => choose(name)}>{name}</button>
        ))}
      </div>
      <ul className="goods" ref={row}>
        {products.map((p) => (
          <Tile key={p.id} product={p} soldOut={words(state.lang).soldOut} focus={state.focus.find((f) => f.product_id === p.id)?.state}
            qty={state.bill?.lines.find((l) => l.product_id === p.id)?.qty ?? 0} busy={!state.session || !!state.waiting} add={add} />
        ))}
      </ul>
    </section>
  );
}

function Tile({ product, qty, focus, soldOut, busy, add }: { product: Product; qty: number; focus?: FocusState; soldOut: string; busy: boolean; add: (id: number) => void }) {
  const look = lookOf(product.label, product.category);
  const empty = product.stock <= 0;
  const classes = ["tile", `paint-${look.color}`, empty && "empty", focus && focus !== "out_of_stock" && focus !== "removed" && "lifted", focus === "out_of_stock" && "ran-out"];
  return (
    <motion.li layout="position" transition={{ type: "spring", stiffness: 380, damping: 36 }} className={classes.filter(Boolean).join(" ")} data-product={product.id}>
      <Pack label={product.label} category={product.category} />
      <span className="name">{look.name}</span>
      <span className="price">{rupees(product.price)}</span>
      {empty ? <span className="gone">{soldOut}</span> : (
        <button disabled={busy || qty >= product.stock} onClick={() => add(product.id)} aria-label={qty ? `Add one more ${product.label}, ${qty} on the bill` : `Add ${product.label}`}>
          {qty ? <b key={qty}>{qty}</b> : <Plus size={22} strokeWidth={2.6} aria-hidden />}
        </button>
      )}
    </motion.li>
  );
}
