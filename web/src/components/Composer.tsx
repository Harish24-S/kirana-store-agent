import { AudioLines, Mic as MicIcon, MicOff, SendHorizontal } from "lucide-react";
import { type FormEvent, useEffect, useRef, useState } from "react";
import type { Mic } from "../state/types";
import type { Shop } from "../state/useShop";
import { MIC } from "../words";
import "./Composer.css";

const HINT: Record<Mic, string> = {
  off: "Type your order, it works the same",
  ready: "Hindi, Hinglish or English",
  listening: "Say what you need",
  thinking: "Checking the shelf",
  speaking: "You can talk over her",
};

/** Talk or type. onMic: what a tap on the microphone does; without it the button is off. */
export function Composer({ shop, mic, onMic }: { shop: Shop; mic: Mic; onMic?: () => void }) {
  const { state, send } = shop;
  const [text, setText] = useState("");
  const field = useRef<HTMLInputElement>(null);
  const ready = !!state.session && !state.waiting && !state.serverDown;

  // Ready to type at once, but no keyboard that jumps up on a phone
  useEffect(() => {
    if (state.session && state.mic === "off" && matchMedia("(pointer: fine)").matches) field.current?.focus();
  }, [state.session, state.mic]);

  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (!ready || !text.trim()) return;
    send(text);
    setText("");
  };
  const Icon = state.mic === "off" ? MicOff : mic === "speaking" ? AudioLines : MicIcon;
  return (
    <footer className={state.done ? "composer done" : "composer"}>
      <button className={`mic ${mic}`} disabled={!onMic || state.mic === "off"} onClick={onMic} aria-label={MIC[mic]}><Icon size={38} strokeWidth={2.2} aria-hidden /></button>
      <div className="doing">
        <p className="status" role="status">{MIC[mic]}</p>
        <p className="hint">{HINT[mic]}</p>
      </div>
      <form onSubmit={submit}>
        <input id="say" ref={field} aria-label="Type the order" placeholder="Type here" value={text} maxLength={300} autoComplete="off" enterKeyHint="send"
          onChange={(e) => setText(e.target.value)} onKeyDown={(e) => e.key === "Escape" && field.current?.blur()} />
        <button disabled={!ready || !text.trim()} aria-label="Send"><SendHorizontal size={24} aria-hidden /></button>
      </form>
    </footer>
  );
}
