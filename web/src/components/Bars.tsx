import { type KeyboardEvent, useLayoutEffect, useRef, useState } from "react";
import { rupees } from "../words";
import "./Bars.css";

const TOP = 26; // room for today's amount over its bar
const FOOT = 26;
const LEFT = 62;

/** Round steps for the scale: 1, 2 or 5 times a power of ten, at most 4 of them. */
export function steps(max: number): number[] {
  const rough = Math.max(max, 1) / 4;
  const ten = 10 ** Math.floor(Math.log10(rough));
  const step = Math.max(1, [1, 2, 5, 10].map((n) => n * ten).find((n) => n >= rough)!);
  return Array.from({ length: Math.ceil(Math.max(max, 1) / step) + 1 }, (_, i) => i * step);
}
const day = (date: string, how: Intl.DateTimeFormatOptions) => new Date(`${date}T00:00`).toLocaleDateString("en-IN", how);

/** Sales per day. The last day is today. Every amount is in the tip (pointer or arrow keys) and in a table for screen readers. */
export function Bars({ days, height }: { days: { date: string; total: number }[]; height: number }) {
  const box = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(0);
  const [on, setOn] = useState<number | null>(null);
  useLayoutEffect(() => {
    const measure = new ResizeObserver(([e]) => setWidth(e.contentRect.width));
    measure.observe(box.current!);
    return () => measure.disconnect();
  }, []);

  const scale = steps(Math.max(...days.map((d) => d.total)));
  const floor = height - FOOT;
  const y = (n: number) => floor - (n / scale.at(-1)!) * (floor - TOP);
  const slot = Math.max(0, width - LEFT) / days.length;
  const x = (i: number) => LEFT + slot * (i + 0.5);
  const thick = Math.min(30, slot * 0.66);
  const last = days.length - 1;
  const bar = (i: number) => {
    const [l, r, t] = [x(i) - thick / 2, x(i) + thick / 2, y(days[i].total)];
    const c = Math.min(thick / 3, floor - t);
    return `M${l} ${floor}V${t + c}Q${l} ${t} ${l + c} ${t}H${r - c}Q${r} ${t} ${r} ${t + c}V${floor}Z`;
  };
  const move = (e: KeyboardEvent) => {
    const by = { ArrowLeft: -1, ArrowRight: 1 }[e.key];
    if (!by) return;
    e.preventDefault();
    setOn(Math.min(last, Math.max(0, (on ?? last) + by)));
  };
  return (
    <div className="bars" ref={box}>
      {width > 0 && (
        <svg height={height} role="img" aria-label="Sales of the last 14 days" tabIndex={0} onKeyDown={move} onFocus={(e) => e.target.matches(":focus-visible") && setOn(last)} onBlur={() => setOn(null)} onPointerLeave={() => setOn(null)}>
          {scale.map((n) => (
            <g key={n}>
              <line className="grid" x1={LEFT} x2={width} y1={y(n)} y2={y(n)} />
              <text x={LEFT - 10} y={y(n) + 5} textAnchor="end">{rupees(n)}</text>
            </g>
          ))}
          {days.map((d, i) => (
            <g key={d.date}>
              {d.total > 0 && <path className={`bar${i === last ? " now" : ""}${i === on ? " on" : ""}`} d={bar(i)} />}
              {/* On a phone there is no room for "1" beside "Today", nor for today's amount, which is right above the chart */}
              {(i === last || i < last - 1 || slot > 34) && <text className={i === last ? "now" : undefined} x={i === last ? Math.min(x(i), width - 20) : x(i)} y={height - 6} textAnchor="middle">{i === last ? "Today" : Number(d.date.slice(8))}</text>}
              <rect x={x(i) - slot / 2} y={0} width={slot} height={height} fill="transparent" onPointerMove={() => setOn(i)} onPointerDown={() => setOn(i)} />
            </g>
          ))}
          {on === null && days[last].total > 0 && slot > 34 && <text className="now" x={width} y={y(days[last].total) - 8} textAnchor="end">{rupees(days[last].total)}</text>}
        </svg>
      )}
      {on !== null && (
        <p className="tip" aria-live="polite" style={{ left: Math.min(width - 62, Math.max(62, x(on))), top: Math.max(44, y(days[on].total) - 6) }}>
          <b>{rupees(days[on].total)}</b>{day(days[on].date, { weekday: "long", day: "numeric", month: "short" })}
        </p>
      )}
      <table className="sr-only">
        <caption>Sales of the last 14 days</caption>
        <tbody>{days.map((d) => <tr key={d.date}><th scope="row">{day(d.date, { day: "numeric", month: "long" })}</th><td>{rupees(d.total)}</td></tr>)}</tbody>
      </table>
    </div>
  );
}
