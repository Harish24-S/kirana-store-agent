import type { CSSProperties, ReactNode } from "react";
import { lookOf, type Shape } from "../goods";
import type { FocusState, Lang, Product } from "../state/types";
import { rupees, words } from "../words";
import "./Pack.css";

const H = 76;
const LIGHT = ["sky", "mint", "lilac", "sand", "peach"]; // these carry ink text, the others white
const dark = { className: "detail", fill: "var(--ink)", opacity: 0.16 };

/** body: the outline, filled with the product's colour. mid: where the words are centred. */
function draw(shape: Shape, w: number): { body: string; detail: ReactNode; mid: number } {
  switch (shape) {
    case "pouch": // sealed flat at the top and the bottom
      return {
        body: `M1 0H${w - 1}V8Q${w - 4} 38 ${w - 1} 68V${H}H1V68Q4 38 1 8Z`,
        detail: <path d={`M1 0H${w - 1}V7H1ZM1 69H${w - 1}V${H}H1Z`} {...dark} />,
        mid: 38,
      };
    case "pillow": // a soft milk or oil pouch
      return {
        body: `M5 6Q${w / 2} 2 ${w - 5} 6Q${w + 1} 40 ${w - 2} ${H - 4}Q${w / 2} ${H + 2} 2 ${H - 4}Q-1 40 5 6Z`,
        detail: <path d={`M4 13Q${w / 2} 9 ${w - 4} 13L${w - 5} 6Q${w / 2} 2 5 6Z`} {...dark} />,
        mid: 42,
      };
    case "box":
      return { body: `M7 4H${w}V${H - 6}L${w - 7} ${H}H0V12Z`, detail: <path d={`M7 4H${w}L${w - 7} 12H0ZM${w} 4V${H - 6}L${w - 7} ${H}V12Z`} {...dark} />, mid: 46 };
    case "bottle": {
      const c = w / 2;
      return {
        body: `M${c - 8} 0H${c + 8}V14Q${w} 20 ${w} 34V${H - 5}Q${w} ${H} ${w - 5} ${H}H5Q0 ${H} 0 ${H - 5}V34Q0 20 ${c - 8} 14Z`,
        detail: <path d={`M${c - 8} 0H${c + 8}V9H${c - 8}Z`} {...dark} />,
        mid: 50,
      };
    }
    case "roll": { // two biscuit packets, one on the other
      const one = (y: number) => `M0 ${y}L6 ${y + 4}H${w - 6}L${w} ${y}V${y + 27}L${w - 6} ${y + 23}H6L0 ${y + 27}Z`;
      const ends = (y: number) => `M0 ${y}L6 ${y + 4}V${y + 23}L0 ${y + 27}ZM${w} ${y}L${w - 6} ${y + 4}V${y + 23}L${w} ${y + 27}Z`;
      return { body: one(H - 54) + one(H - 27), detail: <path d={ends(H - 54) + ends(H - 27)} {...dark} />, mid: H - 13.5 };
    }
    case "bars": { // three soaps
      const one = (y: number, x: number) => `M${x} ${y}H${w - 4 + x}V${y + 20}H${x}Z`;
      return { body: one(H - 64, 3) + one(H - 42, 0) + one(H - 20, 2), detail: <path d={`M3 ${H - 46}H${w - 1}V${H - 44}H3ZM0 ${H - 24}H${w - 4}V${H - 22}H0Z`} {...dark} />, mid: H - 32 };
    }
    case "tray": {
      const n = Math.round(w / 15);
      const step = (w - 8) / n;
      const egg = (x: number, y: number) => `M${x - 6.5} ${y}C${x - 6.5} ${y - 9} ${x - 3} ${y - 15} ${x} ${y - 15}S${x + 6.5} ${y - 9} ${x + 6.5} ${y}Z`;
      const eggs = Array.from({ length: n }, (_, i) => egg(4 + step * (i + 0.5), H - 27)).join("");
      return {
        body: `M0 ${H - 28}H${w}L${w - 5} ${H}H5Z`,
        detail: <path className="detail" d={eggs} fill="var(--panel)" stroke="var(--ink)" strokeOpacity="0.4" />,
        mid: H - 13,
      };
    }
    case "sack": // tied at the top
      return {
        body: `M${w * 0.28} 0H${w * 0.72}L${w * 0.66} 9Q${w - 1} 14 ${w - 1} 44Q${w} ${H} ${w - 7} ${H}H7Q0 ${H} 1 44Q1 14 ${w * 0.34} 9Z`,
        detail: <path d={`M${w * 0.33} 7H${w * 0.67}V11H${w * 0.33}Z`} {...dark} />,
        mid: 46,
      };
    case "loaf":
      return {
        body: `M5 30Q-3 14 12 10H${w - 12}Q${w + 3} 14 ${w - 5} 30V${H - 3}Q${w - 5} ${H} ${w - 8} ${H}H8Q5 ${H} 5 ${H - 3}Z`,
        detail: <path d={`M14 16H${w - 14}V19H14Z`} {...dark} />,
        mid: 48,
      };
  }
}

export function Pack({ product, lang, focus, order = 0 }: { product: Product; lang: Lang; focus?: FocusState; order?: number }) {
  const look = lookOf(product.label, product.category);
  const { body, detail, mid } = draw(look.shape, look.width);
  const empty = product.stock <= 0;
  const first = mid + 5 - (look.words.length - 1) * 7.5;
  const classes = ["pack", LIGHT.includes(look.color) && "light", empty && "empty",
    focus && focus !== "out_of_stock" && "lifted", focus === "out_of_stock" && "ran-out"];
  return (
    <li className={classes.filter(Boolean).join(" ")} data-product={product.id}
      style={{ "--w": look.width, "--wait": `${order * 220}ms` } as CSSProperties}
      aria-label={`${product.label}, ${empty ? words(lang).soldOut : rupees(product.price)}`}>
      <div className="art" aria-hidden>
        <svg viewBox={`0 0 ${look.width} ${H}`}>
          <path className="glow" d={body} />
          <path className="body" d={body} fill={`var(--goods-${look.color})`} />
          {detail}
          {look.words.map((word, i) => <text key={word} x={look.width / 2 - (look.shape === "box" ? 3.5 : look.shape === "bars" ? 2 : 0)} y={(empty ? 20 : first) + i * 15}>{word}</text>)}
        </svg>
        {empty && <span className="gone">{words(lang).soldOut}</span>}
      </div>
      <span className="price" aria-hidden>{rupees(product.price)}</span>
    </li>
  );
}
