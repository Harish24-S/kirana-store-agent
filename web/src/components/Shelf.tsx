import { LayoutGrid, Plus, X } from "lucide-react";
import { motion } from "motion/react";
import { useEffect, useRef, useState } from "react";
import { GROUPS, lookOf, shelfOrder } from "../goods";
import type { FocusState, Product } from "../state/types";
import type { Shop } from "../state/useShop";
import { rupees, words } from "../words";
import { Pack } from "./Pack";
import "./Shelf.css";
import "./Menu.css";

/** What the shop sells, in one or two rows. A tap adds it. What she fetches for the customer comes to the front.
 *  Open (state.menu): the whole menu by category, for somebody who came without a list. */
export function Shelf({ shop }: { shop: Shop }) {
  const { state, add } = shop;
  const [group, setGroup] = useState("All");
  const row = useRef<HTMLUListElement>(null);
  const fetched = state.focus.filter((f) => f.state !== "removed").map((f) => f.product_id);
  const key = fetched.join();
  const menu = state.menu;
  const shown = fetched.length && !menu ? "All" : group;
  const of = GROUPS.find((g) => g.name === shown)?.of;
  const products = shelfOrder(state.products.filter((p) => !of || of.includes(p.category)), state.customer?.usual_items ?? [], fetched);

  useEffect(() => {
    row.current?.scrollTo({ left: 0, behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" });
  }, [key, group]);

  // She opens it at "biscuit", and what she found there comes into sight
  useEffect(() => {
    setGroup((menu?.category && GROUPS.find((g) => g.of.includes(menu.category!))?.name) || "All");
  }, [!!menu, menu?.category, menu?.shown]);
  const all = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const box = all.current;
    const first = menu && key ? box?.querySelector(`[data-product="${key.split(",")[0]}"]`)?.closest("section") : null;
    if (!box || !first) return;
    const top = box.scrollTop + first.getBoundingClientRect().top - box.getBoundingClientRect().top - 6; // its group, with the heading. Only the list may scroll
    box.scrollTo({ top, behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" });
  }, [!!menu, key, group]);
  // "neeche dikhao"
  const moved = menu?.moved;
  useEffect(() => {
    const box = all.current;
    if (box && moved) box.scrollBy({ top: moved.by * box.clientHeight * 0.8, behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" });
  }, [moved?.n]);

  // On a phone the menu lies over the bill. When she has put something on it, the bill comes back by itself; after a tap the menu stays
  const total = state.bill?.total;
  const seen = useRef(total);
  useEffect(() => {
    const hers = total !== undefined && total !== seen.current;
    if (hers && state.replyStale) { // her words come right after the bill; if they do not, it was a tap
      const tap = setTimeout(() => { seen.current = total; }, 900);
      return () => clearTimeout(tap);
    }
    seen.current = total;
    if (!hers || !menu || !matchMedia("(max-width: 900px)").matches) return;
    const timer = setTimeout(() => shop.dispatch({ page: "menu", open: false }), 1300); // first the item lights up
    return () => clearTimeout(timer);
  }, [total, state.replyStale]);

  const t = words(state.lang);
  const tile = (p: Product) => (
    <Tile key={p.id} product={p} soldOut={t.soldOut} focus={state.focus.find((f) => f.product_id === p.id)?.state}
      qty={state.bill?.lines.find((l) => l.product_id === p.id)?.qty ?? 0} busy={!state.session || !!state.waiting} add={add} />
  );
  const choose = (name: string) => {
    setGroup(name);
    if (state.focus.length && !menu) shop.dispatch({ page: "put_back" });
  };
  return (
    <section className={menu ? "shelf open" : "shelf"} aria-label="On the shelf">
      <div className="top">
      <div className="groups" role="group" aria-label="Show">
        {["All", ...GROUPS.map((g) => g.name)].map((name) => (
          <button key={name} aria-pressed={name === shown} onClick={() => choose(name)}>{name}</button>
        ))}
      </div>
      <button className="see-all" aria-expanded={!!menu} onClick={() => shop.dispatch({ page: "menu", open: !menu })}>
        {menu ? <X size={20} strokeWidth={2.6} aria-hidden /> : <LayoutGrid size={19} strokeWidth={2.4} aria-hidden />}
        {!menu ? t.seeAll(state.products.length) : <><span className={state.bill ? "wide" : undefined}>{t.closeMenu}</span>{state.bill && <span className="narrow">{t.showBill(rupees(state.bill.total))}</span>}</>}
      </button>
      </div>
      {menu ? (
        <div className="catalog" ref={all} tabIndex={0} role="group" aria-label="Everything in the shop">
          {GROUPS.filter((g) => shown === "All" || g.name === shown).map((g) => (
            <section key={g.name}>
              <h3>{g.name}</h3>
              <ul>{shelfOrder(state.products.filter((p) => g.of.includes(p.category)), [], []).map(tile)}</ul>
            </section>
          ))}
        </div>
      ) : <ul className="goods" ref={row}>{products.map(tile)}</ul>}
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
