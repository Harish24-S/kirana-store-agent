import { lookOf, type Shape } from "../goods";
import "./Pack.css";

// Everything is drawn in a 100 x 100 box, standing on y = 94. "c" is the product's colour, "d" a darker and "l" a lighter one.
// The light comes from the upper left. It lies over the flat colours as the gradients of PackPaint.
const c = "var(--c)";
const d = "var(--d)";
const l = "var(--l)";
const white = "#fff";
const gold = "#eeb44f";

const POUCH = "M25 8H75Q72.5 30 73.5 50T76 94H24Q27.5 70 26.5 50T25 8Z";
const PILLOW = "M25 12Q50 8 75 12Q80 52 76.5 92Q50 96 23.5 92Q20 52 25 12Z";
const BOTTLE = "M42 17H58V27C58 34 72 35 72 49V88Q72 94 66 94H34Q28 94 28 88V49C28 35 42 34 42 27Z";
const SACK = "M24 13Q50 16 76 13Q81 50 78 91Q50 96 22 91Q19 50 24 13Z";
const ROLL = "M9 53Q50 49 91 53V87Q50 91 9 87Z";
const LOAF = "M15 44C7 37 11 20 29 20H73C90 20 93 37 85 44V89Q85 94 80 94H20Q15 94 15 89Z";

/** The light and the cut-outs every pack shares. Once on the page. */
export const PackPaint = () => (
  <svg className="pack-paint" aria-hidden>
    <defs>
      <linearGradient id="foil">
        <stop offset="0" stopColor="#000" stopOpacity=".16" /><stop offset=".1" stopColor="#fff" stopOpacity=".42" /><stop offset=".2" stopColor="#fff" stopOpacity=".06" />
        <stop offset=".62" stopColor="#000" stopOpacity="0" /><stop offset=".86" stopColor="#000" stopOpacity=".2" /><stop offset=".93" stopColor="#fff" stopOpacity=".16" /><stop offset="1" stopColor="#000" stopOpacity=".26" />
      </linearGradient>
      <linearGradient id="barrel">
        <stop offset="0" stopColor="#000" stopOpacity=".26" /><stop offset=".2" stopColor="#fff" stopOpacity=".4" /><stop offset=".36" stopColor="#fff" stopOpacity="0" />
        <stop offset=".7" stopColor="#000" stopOpacity=".05" /><stop offset="1" stopColor="#000" stopOpacity=".34" />
      </linearGradient>
      <linearGradient id="above" x2="0" y2="1">
        <stop offset="0" stopColor="#fff" stopOpacity=".3" /><stop offset=".4" stopColor="#fff" stopOpacity="0" /><stop offset="1" stopColor="#000" stopOpacity=".24" />
      </linearGradient>
      <radialGradient id="shell" cx=".36" cy=".3" r=".8"><stop offset="0" stopColor="#fffaf2" /><stop offset=".55" stopColor="#f3dcc0" /><stop offset="1" stopColor="#c79a6d" /></radialGradient>
      <radialGradient id="baked" cx=".36" cy=".3" r=".8"><stop offset="0" stopColor="#f6cf8b" /><stop offset=".65" stopColor="#dd9f50" /><stop offset="1" stopColor="#a8692b" /></radialGradient>
      <radialGradient id="ground"><stop offset="0" stopColor="#000" stopOpacity=".34" /><stop offset="1" stopColor="#000" stopOpacity="0" /></radialGradient>
      <pattern id="crimp" width="2.4" height="8" patternUnits="userSpaceOnUse"><path d="M.6 0V8" stroke="#000" strokeOpacity=".2" /><path d="M1.6 0V8" stroke="#fff" strokeOpacity=".22" strokeWidth=".7" /></pattern>
      {Object.entries({ POUCH, PILLOW, BOTTLE, SACK, ROLL, LOAF }).map(([name, path]) => <clipPath key={name} id={`cut-${name}`}><path d={path} /></clipPath>)}
    </defs>
  </svg>
);

/** What is inside, large on the front. Centred on 0, about 50 wide. */
function Inside({ category }: { category: string }) {
  switch (category) {
    case "noodles":
      return <path d={[-14, -7, 0, 7, 14, 21].map((y) => `M-32 ${y}q5.4 -7 10.8 0t10.8 0t10.8 0t10.8 0t10.8 0t10.8 0`).join("")} fill="none" stroke="#ffe9b0" strokeWidth="3.6" strokeLinecap="round" />;
    case "snacks":
      return (
        <g stroke="#c98a2b" strokeWidth=".8">
          <ellipse cx="-12" cy="9" rx="14" ry="10" transform="rotate(-24 -12 9)" fill="url(#baked)" /><ellipse cx="13" cy="12" rx="14" ry="9.5" transform="rotate(20 13 12)" fill="url(#baked)" />
          <ellipse cx="2" cy="-3" rx="14" ry="10" transform="rotate(-8 2 -3)" fill="url(#baked)" />
        </g>
      );
    case "dal":
      return <g><circle r="18" cy="4" fill={l} />{[[-9, -3], [-1, -7], [8, -4], [-12, 5], [-4, 2], [4, 3], [12, 5], [-8, 12], [0, 11], [8, 13], [0, 18]].map(([x, y]) => <ellipse key={`${x} ${y}`} cx={x} cy={y} rx="3.9" ry="3.2" fill={c} stroke={d} strokeWidth=".7" />)}</g>;
    case "sugar":
      return <g fill={white} stroke={d} strokeWidth=".8" strokeLinejoin="round">{[[-9, 9], [9, 10], [0, -3]].map(([x, y]) => <path key={x} transform={`translate(${x} ${y}) rotate(${x * 2})`} d="M-8 -5L0 -9L8 -5V5L0 9L-8 5ZM-8 -5L0 -1L8 -5M0 -1V9" />)}</g>;
    case "tea":
      return <g fill={l}><path d="M0 16C-3 2 -1 -8 0 -16C8 -7 8 6 0 16Z" /><path d="M-3 16C-19 13 -20 1 -19 -5C-9 -3 -3 5 -3 16Z" opacity=".78" /><path d="M3 16C19 13 20 1 19 -5C9 -3 3 5 3 16Z" opacity=".78" /></g>;
    case "rice":
      return <g fill={white}>{[[-10, 2, 24], [0, -8, -18], [10, 0, 38], [-3, 10, 62], [12, 12, -12], [-13, 15, -40]].map(([x, y, r]) => <ellipse key={x} cx={x} cy={y} rx="2.6" ry="7.4" transform={`rotate(${r} ${x} ${y})`} />)}</g>;
    case "atta":
      return <g fill="#ffe2a0"><path d="M-.9 -8H.9V22H-.9Z" />{[-10, -2, 6].map((y) => <path key={y} d={`M0 ${y + 9}C-9 ${y + 8} -10 ${y + 1} -9 ${y - 3}C-3 ${y - 2} 0 ${y + 3} 0 ${y + 9}ZM0 ${y + 9}C9 ${y + 8} 10 ${y + 1} 9 ${y - 3}C3 ${y - 2} 0 ${y + 3} 0 ${y + 9}Z`} />)}<path d="M0 -4C-4 -9 -3 -14 0 -18C3 -14 4 -9 0 -4Z" /></g>;
    default:
      return <circle r="14" cy="4" fill={l} opacity=".9" />;
  }
}

const KIND = new Set(["milk", "atta", "dal", "oil", "tea", "rice", "soap", "bread", "sugar", "eggs"]);
/** The brand as it stands on the pack, in plain letters: one or two lines. Never a real logo. */
function brand(name: string): string[] {
  const words = name.split(" ");
  const own = words.filter((w) => !KIND.has(w.toLowerCase()));
  return (own.length ? own : words).slice(0, 2);
}

function Brand({ name, x = 50, y, wide, most = 15, fill = white }: { name: string; x?: number; y: number; wide: number; most?: number; fill?: string }) {
  const lines = brand(name);
  const size = Math.min(most, lines.length > 1 ? most * 0.84 : most, wide / (Math.max(...lines.map((w) => w.length)) * 0.56));
  return <text x={x} y={y - (lines.length - 1) * size * 0.48} fontSize={size} fill={fill}>{lines.map((w, i) => <tspan key={i} x={x} dy={i ? size * 0.96 : size * 0.34}>{w}</tspan>)}</text>;
}

function Body({ shape, category, name }: { shape: Shape; category: string; name: string }) {
  switch (shape) {
    case "pouch":
      return (
        <>
          <path d={POUCH} fill={c} />
          <g clipPath="url(#cut-POUCH)">
            <path d="M20 54Q50 42 80 54V96H20Z" fill={d} />
            <g transform="translate(50 67)"><Inside category={category} /></g>
            <path d="M20 8H80V15H20ZM20 87H80V94H20Z" fill={d} /><path d="M20 8H80V15H20ZM20 87H80V94H20Z" fill="url(#crimp)" />
          </g>
          <Brand name={name} y={32} wide={42} />
          <path d={POUCH} fill="url(#foil)" />
        </>
      );
    case "pillow":
      return (
        <>
          <path d={PILLOW} fill={white} />
          <g clipPath="url(#cut-PILLOW)">
            <path d="M15 8H85V58C72 70 62 50 48 58S26 68 15 58Z" fill={c} />
            <path d="M50 64C55 71 58 75 58 79.500A8 7.500 0 0 1 42 79.500C42 75 45 71 50 64Z" fill={c} />
            <path d="M15 8H85V17H15Z" fill={d} /><path d="M15 8H85V17H15Z" fill="url(#crimp)" />
          </g>
          <Brand name={name} y={36} wide={44} />
          <path d={PILLOW} fill="url(#foil)" />
        </>
      );
    case "box":
      return (
        <>
          <path d="M70 21L84 13V86L70 94Z" fill={d} /><path d="M70 21L84 13V86L70 94Z" fill="#000" opacity=".18" />
          <path d="M18 21L32 13H84L70 21Z" fill={c} /><path d="M18 21L32 13H84L70 21Z" fill="#fff" opacity=".34" />
          <path d="M18 21H70V94H18Z" fill={c} />
          <path d="M18 54Q44 44 70 54V94H18Z" fill={d} />
          <g transform="translate(44 73)"><Inside category={category} /></g>
          <Brand name={name} x={44} y={38} wide={44} />
          <path d="M18 21H70V94H18Z" fill="url(#above)" />
        </>
      );
    case "bottle":
      return (
        <>
          <path d={BOTTLE} fill={gold} />
          <g clipPath="url(#cut-BOTTLE)">
            <path d="M28 20H72V39H28Z" fill="#fff" opacity=".42" />
            <path d="M26 51H74V84H26Z" fill={c} /><path d="M26 73Q50 65 74 73V84H26Z" fill={d} />
          </g>
          <Brand name={name} y={61} wide={38} most={13} />
          <path d={BOTTLE} fill="url(#barrel)" />
          <rect x="40.500" y="5" width="19" height="13" rx="2.500" fill={c} /><rect x="40.500" y="5" width="19" height="13" rx="2.500" fill="url(#crimp)" /><rect x="40.500" y="5" width="19" height="13" rx="2.500" fill="url(#barrel)" />
        </>
      );
    case "roll":
      return (
        <>
          <path d={ROLL} fill={c} />
          <g clipPath="url(#cut-ROLL)">
            <path d="M5 76Q50 68 95 76V92H5Z" fill={d} />
            <path d="M5 48H16V92H5ZM84 48H95V92H84Z" fill={d} /><path d="M5 48H16V92H5ZM84 48H95V92H84Z" fill="url(#crimp)" />
          </g>
          <Brand name={name} x={37} y={67} wide={36} most={14} />
          <path d={ROLL} fill="url(#above)" />
          <ellipse cx="71" cy="93" rx="20" ry="3" fill="url(#ground)" />
          <circle cx="71" cy="73" r="20" fill="url(#baked)" /><circle cx="71" cy="73" r="16" fill="none" stroke="#a8692b" strokeOpacity=".5" strokeWidth=".9" />
          <g fill="#9a5c22" opacity=".8">{[[65, 65], [76, 64], [71, 73], [62, 75], [80, 76], [68, 83], [76, 84]].map(([x, y]) => <circle key={x} cx={x} cy={y} r="1.300" />)}</g>
        </>
      );
    case "tray": {
      const egg = (x: number, y: number) => <path key={`${x} ${y}`} d={`M${x - 9.5} ${y}C${x - 9.5} ${y - 13} ${x - 5} ${y - 23} ${x} ${y - 23}S${x + 9.5} ${y - 13} ${x + 9.5} ${y}S${x - 9.5} ${y + 10} ${x - 9.5} ${y}Z`} fill="url(#shell)" />;
      return (
        <>
          {[24, 41, 59, 76].map((x) => egg(x, 54))}
          {[16, 33, 50, 67, 84].map((x) => egg(x, 66))}
          <path d="M5 64q8.500 9 17 1q8 9 17 0q11 9 22 0q9 9 17 0q8.500 8 17 -1L90 90Q89 94 85 94H15Q11 94 10 90Z" fill={c} />
          <path d="M5 64q8.500 9 17 1q8 9 17 0q11 9 22 0q9 9 17 0q8.500 8 17 -1L90 90Q89 94 85 94H15Q11 94 10 90Z" fill="url(#above)" />
        </>
      );
    }
    case "sack":
      return (
        <>
          <path d={SACK} fill={c} />
          <g clipPath="url(#cut-SACK)">
            <path d="M15 51Q50 41 85 51V98H15Z" fill={d} />
            <g transform="translate(50 67)"><Inside category={category} /></g>
            <path d="M15 8H85V20Q50 23 15 20Z" fill={l} />
            <path d="M22 18Q50 21 78 18" fill="none" stroke={d} strokeWidth="1.100" strokeDasharray="3 2" />
          </g>
          <Brand name={name} y={36} wide={48} />
          <path d={SACK} fill="url(#foil)" />
        </>
      );
    case "loaf":
      return (
        <>
          <path d={LOAF} fill="url(#baked)" />
          <path d="M22 45C14 39 17 27 31 27H70C85 27 86 39 78 45V94H22Z" fill="#fdeccd" />
          <g clipPath="url(#cut-LOAF)"><path d="M10 53Q50 47 90 53V96H10Z" fill={c} /><path d="M10 80Q50 72 90 80V96H10Z" fill={d} /></g>
          <Brand name={name} y={66} wide={54} most={16} />
          <path d={LOAF} fill="url(#foil)" />
        </>
      );
    case "soap":
      return (
        <>
          <path d="M8 56L22 46H94L80 56Z" fill={c} /><path d="M8 56L22 46H94L80 56Z" fill="#fff" opacity=".38" />
          <path d="M80 56L94 46V83L80 94Z" fill={d} /><path d="M80 56L94 46V83L80 94Z" fill="#000" opacity=".16" />
          <path d="M8 56H80V94H8Z" fill={c} />
          <path d="M8 84Q44 74 80 84V94H8Z" fill={d} />
          <Brand name={name} x={44} y={71} wide={56} most={18} />
          <path d="M8 56H80V94H8Z" fill="url(#above)" />
        </>
      );
  }
}

// The low ones move up to the middle of their box
const LOW: Partial<Record<Shape, number>> = { roll: 23, soap: 20, tray: 12, loaf: 7 };

/** A picture of the product, drawn from its kind and its colour. Never a real logo. standing: on the bottom of its box, beside others. */
export function Pack({ label, category, size, standing }: { label: string; category: string; size?: number; standing?: boolean }) {
  const look = lookOf(label, category);
  return (
    <svg className={`pack paint-${look.color}`} viewBox={`0 ${standing ? 0 : LOW[look.shape] ?? 0} 100 100`} width={size} height={size} aria-hidden>
      <ellipse cx="50" cy="94" rx="42" ry="5" fill="url(#ground)" />
      <Body shape={look.shape} category={category} name={look.name} />
    </svg>
  );
}
