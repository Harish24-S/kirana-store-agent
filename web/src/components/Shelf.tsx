import { useEffect, useRef } from "react";
import type { Focus, Lang, Product } from "../state/types";
import { Pack } from "./Pack";
import "./Shelf.css";

export function Shelf({ boards, focus, lang, decoration }: { boards: Product[][][]; focus: Focus[]; lang: Lang; decoration?: boolean }) {
  const shelf = useRef<HTMLElement>(null);

  // On a narrow screen the shelf slides to what is being talked about, a product that ran out first
  useEffect(() => {
    const target = focus.find((f) => f.state === "out_of_stock") ?? focus[0];
    const pack = target && shelf.current?.querySelector<HTMLElement>(`[data-product="${target.product_id}"]`);
    if (!pack) return;
    for (let box = pack.parentElement; box && box !== shelf.current?.parentElement; box = box.parentElement) {
      if (box.scrollWidth <= box.clientWidth) continue;
      const left = pack.getBoundingClientRect().left - box.getBoundingClientRect().left + box.scrollLeft - box.clientWidth / 3;
      box.scrollTo({ left, behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" });
    }
  }, [focus]);

  return (
    <section className="shelf" ref={shelf} aria-label="On the shelf" aria-hidden={decoration}>
      {boards.map((groups, i) => (
        <div className="shelf-row" key={i}>
          <div className="board">
            {groups.map((group) => (
              <ul key={group[0].category} aria-label={group[0].category}>
                {group.map((p) => {
                  const order = focus.findIndex((f) => f.product_id === p.id);
                  return <Pack key={p.id} product={p} lang={lang} focus={focus[order]?.state} order={Math.max(order, 0)} />;
                })}
              </ul>
            ))}
          </div>
        </div>
      ))}
    </section>
  );
}
