import { lookOf, type Shape } from "../goods";
import "./Pack.css";

// Everything is drawn in a 100 x 100 box, standing on y = 96. "c" is the product's colour, "d" a darker and "l" a lighter one.
const c = "var(--c)";
const d = "var(--d)";
const l = "var(--l)";
const white = "#fff";
const shine = { fill: white, opacity: 0.28 };

/** The little picture on the label says what kind of thing it is. */
function Sign({ category, x, y }: { category: string; x: number; y: number }) {
  const line = { fill: "none", stroke: d, strokeWidth: 3.2, strokeLinecap: "round" as const };
  const art = {
    noodles: <path d="M-11 -6q3.7 -5 7.4 0t7.4 0t7.4 0M-11 1q3.7 -5 7.4 0t7.4 0t7.4 0M-11 8q3.7 -5 7.4 0t7.4 0t7.4 0" {...line} />,
    snacks: <path d="M-11 5Q-9 -10 2 -9Q12 -7 10 3Q4 9 -2 6Q-7 4 -11 5ZM-4 0h.1M3 -3h.1M4 3h.1" fill={c} stroke={d} strokeWidth="2.6" strokeLinecap="round" strokeLinejoin="round" />,
    dal: <g fill={d}><circle cx="-7" cy="5" r="4" /><circle cx="2" cy="6" r="4" /><circle cx="9" cy="2" r="3.4" /><circle cx="-2" cy="-3" r="4" /><circle cx="5" cy="-7" r="3.4" /><circle cx="-9" cy="-4" r="3.2" /></g>,
    milk: <path d="M0 -12C6 -4 9 0 9 4A9 8.5 0 0 1 -9 4C-9 0 -6 -4 0 -12Z" fill={c} />,
    oil: <path d="M0 -12C6 -4 9 0 9 4A9 8.5 0 0 1 -9 4C-9 0 -6 -4 0 -12Z" fill={c} />,
    tea: <path d="M-9 8C-11 -5 -2 -12 11 -11C12 2 5 11 -9 8ZM-9 8L4 -4" fill={c} stroke={d} strokeWidth="2.4" strokeLinecap="round" strokeLinejoin="round" />,
    sugar: <path d="M-10 -1L-1 -5V5L-10 9ZM-1 -5L9 -1V9L-1 5ZM-10 -1L0 -9L9 -1L-1 3.6Z" fill={white} stroke={d} strokeWidth="2.4" strokeLinejoin="round" />,
    rice: <g fill={d}><ellipse cx="-6" cy="3" rx="2.7" ry="6" transform="rotate(24 -6 3)" /><ellipse cx="2" cy="-4" rx="2.7" ry="6" transform="rotate(-18 2 -4)" /><ellipse cx="7" cy="5" rx="2.7" ry="6" transform="rotate(38 7 5)" /></g>,
    atta: <g fill={d}><path d="M-1.3 -9h2.6V12h-2.6Z" /><path d="M0 -3C-7 -3 -8 -8 -8 -10C-3 -10 0 -8 0 -3ZM0 -3C7 -3 8 -8 8 -10C3 -10 0 -8 0 -3ZM0 5C-7 5 -8 0 -8 -2C-3 -2 0 0 0 5ZM0 5C7 5 8 0 8 -2C3 -2 0 0 0 5Z" /></g>,
  }[category];
  return art ? <g transform={`translate(${x} ${y})`}>{art}</g> : null;
}

const teeth = (x: number, y: number, n: number, step: number, up: number) => `M${x} ${y}` + Array.from({ length: n }, () => `l${step / 2} ${-up}l${step / 2} ${up}`).join("");

function Body({ shape, category }: { shape: Shape; category: string }) {
  switch (shape) {
    case "pouch":
      return (
        <>
          <path d={`${teeth(22, 10, 8, 7, 4)}Q74 50 78 92H22Q26 50 22 10Z`} fill={c} />
          <path d={`${teeth(22, 10, 8, 7, 4)}L77.3 18H22.7ZM22.6 85H77.4L78 92l-3.5 4l-3.5 -4l-3.5 4l-3.5 -4l-3.5 4l-3.5 -4l-3.5 4l-3.5 -4l-3.5 4l-3.5 -4l-3.5 4l-3.5 -4l-3.5 4l-3.5 -4l-3.5 4L22 92Z`} fill={d} />
          <ellipse cx="50" cy="52" rx="20" ry="21" fill={l} />
          <path d="M29 22Q32 50 29 80H33Q36 50 33 22Z" {...shine} />
          <Sign category={category} x={50} y={52} />
        </>
      );
    case "pillow":
      return (
        <>
          <path d="M24 14Q50 8 76 14Q82 54 77 92Q50 99 23 92Q18 54 24 14Z" fill={c} />
          <path d="M24 14Q50 8 76 14L77 22Q50 16 23 22Z" fill={d} />
          <path d="M20.5 60Q36 52 50 60T79.5 60Q79.5 78 77 92Q50 99 23 92Q20.5 78 20.5 60Z" fill={white} opacity="0.9" />
          <circle cx="50" cy="48" r="17" fill={l} />
          <path d="M28 28Q25 48 27 74L31 74Q29 48 32 27Z" {...shine} />
          <Sign category={category} x={50} y={49} />
        </>
      );
    case "box":
      return (
        <>
          <path d="M20 22L32 12H82V86L70 96H20Z" fill={c} />
          <path d="M70 22L82 12V86L70 96ZM20 22L32 12H82L70 22Z" fill={d} />
          <rect x="26" y="34" width="38" height="44" rx="4" fill={l} />
          <Sign category={category} x={45} y={56} />
        </>
      );
    case "bottle":
      return (
        <>
          <path d="M41 16H59V30Q74 36 74 52V90Q74 96 68 96H32Q26 96 26 90V52Q26 36 41 30Z" fill={c} />
          <rect x="39" y="6" width="22" height="13" rx="3" fill={d} />
          <rect x="26" y="50" width="48" height="33" fill={l} />
          <path d="M33 44Q34 38 41 35V39Q37 41 37 47H33Z" {...shine} />
          <Sign category={category} x={50} y={67} />
        </>
      );
    case "roll":
      return (
        <>
          <path d="M4 42L14 48H86L96 42V90L86 84H14L4 90Z" fill={c} />
          <path d="M4 42L14 48V84L4 90L8 78L4 66L8 54ZM96 42L86 48V84L96 90L92 78L96 66L92 54Z" fill={d} />
          <path d="M14 52H86V56H14Z" {...shine} />
          <rect x="24" y="59" width="30" height="15" rx="7.5" fill={l} />
          <circle cx="68" cy="72" r="21" fill="#e9b872" />
          <circle cx="68" cy="72" r="21" fill="none" stroke="#b9793a" strokeWidth="3" strokeDasharray="4 3.3" />
          <g fill="#b9793a"><circle cx="61" cy="66" r="2.3" /><circle cx="72" cy="63" r="2.3" /><circle cx="77" cy="73" r="2.3" /><circle cx="66" cy="76" r="2.3" /><circle cx="58" cy="77" r="1.9" /><circle cx="72" cy="83" r="1.9" /></g>
        </>
      );
    case "tray": {
      const egg = (x: number, y: number) => `M${x - 9} ${y}C${x - 9} ${y - 12} ${x - 4.5} ${y - 21} ${x} ${y - 21}S${x + 9} ${y - 12} ${x + 9} ${y}Z`;
      return (
        <>
          <path d={[24, 41, 59, 76].map((x) => egg(x, 52)).join("")} fill="#f3dcc2" />
          <path d={[15, 33, 50, 67, 85].map((x) => egg(x, 64)).join("")} fill="#fdf1e4" stroke="#e4c8a8" strokeWidth="1.5" />
          <path d="M4 62q5.1 7 10.2 0t10.2 0t10.2 0t10.2 0t10.2 0t10.2 0t10.2 0t10.2 0t10.2 0L90 92Q89 96 84 96H16Q11 96 10 92Z" fill={c} />
          <path d="M10.6 84H89.4L88 92Q87 96 82 96H18Q13 96 12 92Z" fill={d} />
        </>
      );
    }
    case "sack":
      return (
        <>
          <path d="M37 6H63L59 17Q82 26 82 62Q82 96 70 96H30Q18 96 18 62Q18 26 41 17Z" fill={c} />
          <path d="M39 15H61V21H39Z" fill={d} />
          <path d="M27 40Q24 54 26 76H30Q29 54 32 37Z" {...shine} />
          <rect x="33" y="42" width="35" height="38" rx="5" fill={l} />
          <Sign category={category} x={50.5} y={60} />
        </>
      );
    case "loaf":
      return (
        <>
          <path d="M14 46Q6 24 28 22H72Q94 24 86 46V90Q86 96 80 96H20Q14 96 14 90Z" fill="#d99a55" />
          <path d="M21 47Q14 30 30 29H70Q86 30 79 47V86Q79 89 76 89H24Q21 89 21 86Z" fill="#fbe7c8" />
          <path d="M14 58H86V90Q86 96 80 96H20Q14 96 14 90Z" fill={c} />
          <rect x="30" y="66" width="40" height="20" rx="10" fill={l} />
        </>
      );
    case "soap":
      return (
        <>
          <path d="M8 52L20 42H92V80L80 92H8Z" fill={c} />
          <path d="M80 52L92 42V80L80 92ZM8 52L20 42H92L80 52Z" fill={d} />
          <ellipse cx="44" cy="72" rx="25" ry="12" fill={l} />
          <g fill={white} stroke={c} strokeWidth="2.5"><circle cx="34" cy="26" r="9" /><circle cx="52" cy="18" r="6" /><circle cx="61" cy="31" r="4.5" /></g>
        </>
      );
  }
}

/** A picture of the product, drawn from its kind and its colour. Never a real logo. */
export function Pack({ label, category, size }: { label: string; category: string; size?: number }) {
  const look = lookOf(label, category);
  return (
    <svg className={`pack paint-${look.color}`} viewBox="0 0 100 100" width={size} height={size} aria-hidden>
      <Body shape={look.shape} category={category} />
    </svg>
  );
}
