import { Check, RotateCcw, Settings, Square } from "lucide-react";
import { type ReactNode, useEffect, useRef, useState } from "react";
import type { Shop } from "../state/useShop";
import type { Lang } from "../state/types";
import type { Voice } from "../voice/useVoice";
import { HOLD, SHOP, SHOW_FACE } from "../words";
import { Microphones } from "./Microphones";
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

const Switch = ({ on, set, children }: { on: boolean; set: (on: boolean) => void; children: ReactNode }) => (
  <button role="switch" aria-checked={on} onClick={() => set(!on)}>{on ? <Check size={20} aria-hidden /> : <Square size={20} aria-hidden />} {children}</button>
);

export function TopBar({ shop, voice }: { shop: Shop; voice: Voice }) {
  const { state, dispatch, setLang, open: view } = shop;
  const [open, setOpen] = useState(false);
  const [asking, setAsking] = useState(false);
  const gear = useRef<HTMLDivElement>(null);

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
            {state.voice.available && (
              <>
                <Switch on={voice.prefs.holdToTalk} set={(holdToTalk) => voice.change({ holdToTalk })}>{HOLD}</Switch>
                <Switch on={voice.prefs.sounds} set={(sounds) => voice.change({ sounds })}>Sounds</Switch>
                {voice.room && <Switch on={voice.prefs.face} set={(face) => voice.change({ face })}>{SHOW_FACE}</Switch>}
                {state.voice.on && state.mic !== "connecting" && <Microphones voice={voice} />}
              </>
            )}
            <Switch on={state.showCalls} set={(show) => dispatch({ page: "calls", show })}>Show MCP calls <kbd>M</kbd></Switch>
            <button onClick={() => { setOpen(false); setAsking(true); }}><RotateCcw size={20} aria-hidden /> Reset demo</button>
          </div>
        )}
      </div>
      {asking && <ResetDialog shop={shop} close={() => setAsking(false)} />}
    </header>
  );
}
