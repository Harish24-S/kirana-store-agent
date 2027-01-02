import { Check, RotateCcw, Settings, Square } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import type { Shop } from "../state/useShop";
import type { Lang } from "../state/types";
import { SHOP } from "../words";
import { ResetDialog } from "./ResetDialog";
import "./TopBar.css";

function Language({ lang, set }: { lang: Lang; set: (l: Lang) => void }) {
  return (
    <div className="switch lang" role="group" aria-label="Language">
      <button lang="hi" aria-pressed={lang === "hi"} onClick={() => set("hi")}>हिंदी</button>
      <button aria-pressed={lang === "en"} onClick={() => set("en")}>English</button>
    </div>
  );
}

const Mark = () => (
  <svg viewBox="-16 -16 32 32" aria-hidden>
    {Array.from({ length: 10 }, (_, i) => <circle key={i} cx="0" cy="-9.5" r="5.2" transform={`rotate(${i * 36})`} fill="var(--marigold)" />)}
    <circle r="7.5" fill="var(--marigold-deep)" />
  </svg>
);

export function TopBar({ shop }: { shop: Shop }) {
  const { state, dispatch, setLang } = shop;
  const [open, setOpen] = useState(false);
  const [asking, setAsking] = useState(false);
  const gear = useRef<HTMLDivElement>(null);
  const view = (v: "counter" | "store") => dispatch({ command: "view_changed", payload: { view: v } });

  useEffect(() => {
    if (!open) return;
    const away = (e: PointerEvent) => !gear.current?.contains(e.target as Node) && setOpen(false);
    const esc = (e: KeyboardEvent) => e.key === "Escape" && setOpen(false);
    document.addEventListener("pointerdown", away);
    document.addEventListener("keydown", esc);
    return () => {
      document.removeEventListener("pointerdown", away);
      document.removeEventListener("keydown", esc);
    };
  }, [open]);

  return (
    <header className="sign">
      <h1><Mark />{SHOP}</h1>
      <div className="switch" role="group" aria-label="Page">
        <button aria-pressed={state.view === "counter"} onClick={() => view("counter")}>Counter</button>
        <button aria-pressed={state.view === "store"} onClick={() => view("store")}>Store</button>
      </div>
      <Language lang={state.lang} set={setLang} />
      <div className="gear" ref={gear}>
        <button aria-label="Settings" aria-expanded={open} onClick={() => setOpen(!open)}><Settings size={24} aria-hidden /></button>
        {open && (
          <div className="menu">
            <Language lang={state.lang} set={setLang} />
            <button role="switch" aria-checked={state.showCalls} onClick={() => dispatch({ page: "calls", show: !state.showCalls })}>
              {state.showCalls ? <Check size={20} aria-hidden /> : <Square size={20} aria-hidden />} Show MCP calls <kbd>M</kbd>
            </button>
            <button onClick={() => { setOpen(false); setAsking(true); }}><RotateCcw size={20} aria-hidden /> Reset demo</button>
          </div>
        )}
      </div>
      {asking && <ResetDialog shop={shop} close={() => setAsking(false)} />}
    </header>
  );
}
