import { Mic as MicIcon, MicOff, SendHorizontal } from "lucide-react";
import { type FormEvent, useEffect, useRef, useState } from "react";
import type { Shop } from "../state/useShop";
import { MIC, type Mic } from "../words";
import "./Dock.css";

export function Dock({ shop }: { shop: Shop }) {
  const { state, send } = shop;
  const [text, setText] = useState("");
  const field = useRef<HTMLInputElement>(null);
  const mic: Mic = state.waiting ? "thinking" : "off"; // the other three come with voice
  const ready = !!state.session && !state.waiting && !state.serverDown;

  // Ready to type at once, but no keyboard that jumps up on a phone
  useEffect(() => {
    if (state.session && matchMedia("(pointer: fine)").matches) field.current?.focus();
  }, [state.session]);

  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (!ready || !text.trim()) return;
    send(text);
    setText("");
  };
  return (
    <footer className="dock">
      <form onSubmit={submit}>
        <label htmlFor="say">Type the order</label>
        <input id="say" ref={field} value={text} maxLength={300} autoComplete="off" enterKeyHint="send"
          onChange={(e) => setText(e.target.value)} onKeyDown={(e) => e.key === "Escape" && field.current?.blur()} />
        <button disabled={!ready || !text.trim()} aria-label="Send"><span>Send</span><SendHorizontal size={22} aria-hidden /></button>
      </form>
      <button className={`mic ${mic}`} disabled aria-label={MIC[mic]}>{mic === "off" ? <MicOff size={34} aria-hidden /> : <MicIcon size={34} aria-hidden />}</button>
      <p className="status" role="status">{MIC[mic]}{mic === "off" && <small>Please type for now</small>}</p>
    </footer>
  );
}
