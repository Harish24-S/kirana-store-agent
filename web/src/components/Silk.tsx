import { useReducedMotion } from "motion/react";
import { useEffect, useRef } from "react";
import type { Mic } from "../state/types";
import { level } from "../voice/level";
import "./Silk.css";

const THREADS = 64;
const STEP = 13; // pixels between two points of a thread
type Rgb = [number, number, number];
// From the first thread to the last: turmeric, saffron, chilli, rose
const SPICE: Rgb[] = [[255, 214, 120], [255, 181, 46], [250, 120, 40], [232, 62, 62], [226, 74, 128]];
const LEAVES: Rgb[] = [[255, 226, 140], [196, 236, 140], [92, 214, 150], [30, 170, 120], [120, 224, 200]];

const paint = (stops: Rgb[]) => Array.from({ length: THREADS }, (_, i) => {
  const at = (i / (THREADS - 1)) * (stops.length - 1);
  const from = stops[Math.floor(at)];
  const to = stops[Math.ceil(at)];
  const edge = i === 0 || i === THREADS - 1 ? 0.85 : 0.26 + 0.18 * (i % 3 === 0 ? 1 : 0);
  return `rgb(${from.map((c, k) => Math.round(c + (to[k] - c) * (at % 1))).join(" ")} / ${edge})`;
});
const spice = paint(SPICE);
const leaves = paint(LEAVES);

/** A length of silk that moves with the voice: the customer's while she listens, hers while she speaks.
 *  It keeps to the room above the words (.lines beside it). at, room: where it hangs when there are no words, as parts of the height.
 *  done: the order is confirmed. It turns green and is shaken once. */
export function Silk({ mic, done = false, at = 0.4, room = 0.62 }: { mic: Mic; done?: boolean; at?: number; room?: number }) {
  const box = useRef<HTMLCanvasElement>(null);
  const still = useReducedMotion();
  const now = useRef({ mic, done, since: 0 });
  if (now.current.done !== done) now.current.since = performance.now();
  now.current.mic = mic;
  now.current.done = done;

  useEffect(() => {
    const canvas = box.current!;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;
    const words = canvas.parentElement!.querySelector(".lines");
    let [w, h, middle, reach] = [0, 0, 0, 0];
    let aim = { middle: 0, reach: 0 };
    const measure = () => {
      const own = canvas.getBoundingClientRect();
      if (own.width !== w || own.height !== h) {
        [w, h] = [own.width, own.height];
        const sharp = Math.min(devicePixelRatio, 1.5);
        canvas.width = Math.round(w * sharp);
        canvas.height = Math.round(h * sharp);
        ctx.setTransform(sharp, 0, 0, sharp, 0, 0);
      }
      const first = words?.firstElementChild;
      const free = first ? Math.max(40, first.getBoundingClientRect().top - own.top) : 0;
      aim = words ? { middle: (free || h * 0.6) * 0.46, reach: (free || h * 0.6) * 0.86 } : { middle: h * at, reach: h * room };
      if (!reach) ({ middle, reach } = aim);
    };
    let loud = 0;
    let think = 0;
    const draw = (ms: number) => {
      const t = ms / 1000;
      const { mic, done, since } = now.current;
      const heard = mic === "speaking" ? level.agent : mic === "listening" ? level.customer : 0;
      loud += (Math.min(heard, 1) - loud) * (heard > loud ? 0.35 : 0.08); // rises fast, settles slowly
      think += ((mic === "thinking" || mic === "connecting" ? 1 : 0) - think) * 0.08;
      middle += (aim.middle - middle) * 0.08;
      reach += (aim.reach - reach) * 0.08;
      const shake = done && since ? Math.exp(-(ms - since) / 700) : 0;
      const stir = loud + shake;
      const colors = done ? leaves : spice;
      ctx.clearRect(0, 0, w, h);
      ctx.globalCompositeOperation = "lighter";
      ctx.lineWidth = 1 + stir * 0.5;
      ctx.globalAlpha = Math.min(1, 0.72 + stir * 0.28);
      const folds = 2.2 + w / 520;
      for (let i = 0; i < THREADS; i++) {
        const u = i / (THREADS - 1);
        ctx.strokeStyle = colors[i];
        ctx.beginPath();
        for (let x = -STEP; x <= w + STEP; x += STEP) {
          const p = x / w;
          const wide = reach * (0.34 + 0.15 * Math.sin(p * 4.1 - t * 0.42) + stir * 0.2);
          const turn = p * folds * 1.9 + t * 0.33 + u * 0.95;
          const sway = Math.sin(p * folds + t * 0.4) * reach * 0.17;
          const voice = stir * Math.sin(p * 26 - t * 8.5 + u * 5) * reach * 0.13 * Math.sin(Math.PI * Math.min(1, Math.max(0, p)));
          const pass = think * Math.exp(-(((p - ((t * 0.7) % 1.5) + 0.25) * 7) ** 2)) * reach * 0.3 * (u - 0.5);
          ctx.lineTo(x, middle + sway + Math.cos(turn) * (u - 0.5) * 2 * wide + voice + pass);
        }
        ctx.stroke();
      }
    };
    let up = still; // a new screen comes first, the silk a moment later: it must not hold up the answer to a tap
    const see = new ResizeObserver(() => {
      if (!up) return;
      measure();
      if (still) [middle, reach] = [aim.middle, aim.reach];
      draw(still ? 4000 : performance.now());
    });
    see.observe(canvas);
    if (words) see.observe(words);
    if (still) return () => see.disconnect();
    let frame = 0;
    let n = 0;
    let last = 0;
    const loop = (ms: number) => {
      const busy = now.current.mic !== "off" && now.current.mic !== "ready" && now.current.mic !== "muted";
      if (n % 20 === 0) measure();
      n++;
      if (busy || ms - last > 30) { // half the frames are enough while nobody talks
        last = ms;
        draw(ms);
      }
      frame = requestAnimationFrame(loop);
    };
    const start = setTimeout(() => {
      up = true;
      frame = requestAnimationFrame(loop);
    }, 60);
    return () => {
      clearTimeout(start);
      see.disconnect();
      cancelAnimationFrame(frame);
    };
  }, [still, at, room]);

  return <canvas className="silk" ref={box} aria-hidden />;
}
