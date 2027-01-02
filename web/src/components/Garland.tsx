import { useReducedMotion } from "motion/react";
import { useEffect, useLayoutEffect, useRef, useState } from "react";
import type { Mic } from "../state/types";
import { level } from "../voice/level";
import "./Garland.css";

const STEP = 34; // pixels between two strings
const BEAD = 15; // pixels between two flowers on a string
const LONGEST = 11; // flowers
const BROW = 0.34; // how far down her eyebrows are
const LEAF = 30; // the leaf at the end, and a little air
const flower = Array.from({ length: 9 }, (_, i) => {
  const a = (i / 9) * Math.PI * 2;
  return `M${(Math.cos(a) * 5).toFixed(1)} ${(Math.sin(a) * 5).toFixed(1)}m-3.9 0a3.9 3.9 0 1 0 7.8 0a3.9 3.9 0 1 0 -7.8 0`;
}).join("");

/** How many flowers hang down when nobody speaks. drape: how much longer the strings get towards the right. */
const atRest = (x: number, i: number, drape: number) => 0.9 + (i % 2) * 0.75 + drape * x ** 3;

/** The marigold garland over the counter. Its strings drop with the voice: the customer's while she listens, hers while she speaks. */
export function Garland({ mic, drape = 1.1 }: { mic: Mic; drape?: number }) {
  const box = useRef<SVGSVGElement>(null);
  const strings = useRef<(SVGGElement | null)[]>([]);
  const [width, setWidth] = useState(0);
  const still = useReducedMotion();
  const count = Math.floor(width / STEP);
  const moving = !still && (mic === "listening" || mic === "speaking" || mic === "thinking");

  useLayoutEffect(() => {
    const see = new ResizeObserver(([e]) => setWidth(Math.round(e.contentRect.width)));
    see.observe(box.current!);
    return () => see.disconnect();
  }, []);

  useEffect(() => {
    const words = box.current!.parentElement!.querySelector(".lines");
    let most = LONGEST; // flowers that fit above the words
    let free = LONGEST; // and above her eyes, if her face is there
    let side = Infinity; // where her face begins
    const measure = () => {
      const first = words?.firstElementChild;
      most = first ? Math.min(LONGEST, Math.max(1, (first.getBoundingClientRect().top - box.current!.getBoundingClientRect().top - LEAF) / BEAD)) : LONGEST;
      const face = box.current!.parentElement!.querySelector(".with-face > .face")?.getBoundingClientRect();
      const own = box.current!.getBoundingClientRect();
      side = face ? face.left - own.left : Infinity;
      free = face ? Math.min(LONGEST, Math.max(1, (face.top + face.height * BROW - own.top - LEAF) / BEAD)) : LONGEST;
    };
    const hang = (i: number, more: number) => {
      const shown = Math.min(atRest(i / Math.max(count - 1, 1), i, drape) + more, (i + 0.5) * STEP > side ? free : most);
      const g = strings.current[i];
      if (g) g.style.transform = `translate(${(i + 0.5) * STEP}px, ${(shown - LONGEST) * BEAD}px)`;
    };
    const rest = () => {
      measure();
      for (let i = 0; i < count; i++) hang(i, 0);
    };
    if (!moving) {
      rest();
      const see = words && new ResizeObserver(rest);
      if (words) see!.observe(words);
      return () => see?.disconnect();
    }
    let frame = 0;
    let ticks = 0;
    let loud = 0;
    const draw = (now: number) => {
      if (ticks++ % 20 === 0) measure();
      const t = now / 1000;
      const heard = mic === "speaking" ? level.agent : level.customer;
      loud += (Math.min(heard, 1) - loud) * (heard > loud ? 0.45 : 0.12); // drops fast, rises slowly
      const reach = Math.min(1.5, Math.max(0.3, (most - 1.3) / 4.2));
      for (let i = 0; i < count; i++) {
        const own = 0.5 + 0.5 * Math.sin(i * 2.4 + t * 5.2) * Math.sin(i * 0.9 - t * 3.1);
        const wave = mic === "thinking" ? Math.max(0, Math.sin(t * 4.5 - i * 0.42)) ** 3 * 1.6 : 0.25 * Math.sin(t * 1.8 + i * 0.5) + 0.25;
        hang(i, (loud * (1 + own * 3.2) + wave) * reach);
      }
      frame = requestAnimationFrame(draw);
    };
    frame = requestAnimationFrame(draw);
    return () => cancelAnimationFrame(frame);
  }, [count, drape, mic, moving]);

  return (
    <svg className={moving ? "garland moving" : "garland"} ref={box} aria-hidden>
      <defs>
        <g id="flower-a"><path d={flower} fill="var(--marigold)" /><circle r="3.1" fill="var(--marigold-deep)" /></g>
        <g id="flower-b"><path d={flower} fill="var(--marigold-deep)" /><circle r="3.1" fill="#c9560c" /></g>
      </defs>
      {Array.from({ length: count }, (_, i) => (
        <g key={i} ref={(g) => { strings.current[i] = g; }}>
          <path d={`M0 ${LONGEST * BEAD + 2}C-7 ${LONGEST * BEAD + 8} -6 ${LONGEST * BEAD + 17} 0 ${LONGEST * BEAD + 25}C6 ${LONGEST * BEAD + 17} 7 ${LONGEST * BEAD + 8} 0 ${LONGEST * BEAD + 2}Z`} fill="#2c9a5b" />
          {Array.from({ length: LONGEST }, (_, b) => <use key={b} href={(b + i) % 2 ? "#flower-a" : "#flower-b"} y={(b + 1) * BEAD - 6} />)}
        </g>
      ))}
    </svg>
  );
}
