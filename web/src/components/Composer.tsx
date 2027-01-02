import { AudioLines, Mic as MicIcon, MicOff, SendHorizontal } from "lucide-react";
import { type FormEvent, useEffect, useRef, useState } from "react";
import type { Mic } from "../state/types";
import type { Shop } from "../state/useShop";
import type { Voice } from "../voice/useVoice";
import { HOLD, MIC, NOTES, WEAK, words } from "../words";
import "./Composer.css";

const HINT: Record<Mic, string> = {
  off: "Type your order, it works the same",
  ready: "Hindi, Hinglish or English",
  connecting: "Allow the microphone if asked",
  listening: "Say what you need",
  thinking: "Checking the shelf",
  speaking: "You can talk over her",
  muted: "Tap to turn it on",
};

/** Talk or type. onMic: what a tap on the microphone does. In "hold to talk" the button is held instead. */
export function Composer({ shop, mic, voice, onMic }: { shop: Shop; mic: Mic; voice: Voice; onMic?: () => void }) {
  const { state, send } = shop;
  const [text, setText] = useState("");
  const field = useRef<HTMLInputElement>(null);
  const store = state.view === "store";
  const ready = (!!state.session || store) && !state.waiting && !state.serverDown;

  // Ready to type at once, but no keyboard that jumps up on a phone
  useEffect(() => {
    if (state.session && !store && state.mic === "off" && matchMedia("(pointer: fine)").matches) field.current?.focus();
  }, [state.session, state.mic, store]);

  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (!ready || !text.trim()) return;
    send(text);
    setText("");
  };
  const { on, hold, noisy, weak, note } = state.voice;
  const holds = on && hold;
  const status = holds && mic === "ready" ? HOLD : MIC[mic];
  const hint = holds && mic === "ready" ? "Or hold the space bar" : store && (mic === "off" || mic === "listening") ? "Ask about the shop" : HINT[mic];
  const line = note ? NOTES[note] : weak ? WEAK : noisy && !hold ? words(state.lang).noisy : null;
  const Icon = state.mic === "off" || mic === "muted" ? MicOff : mic === "speaking" ? AudioLines : MicIcon;
  return (
    <footer className={`composer${state.done && !store ? " done" : ""}${on ? " calling" : ""}`}>
      {line || holds ? (
        <p className="aside" role="status">
          {line}
          {!note && !weak && noisy && !hold && <button onClick={() => voice.setHold(true)}>Use the button</button>}
          {holds && <button onClick={() => voice.setHold(false)}>Keep listening</button>}
        </p>
      ) : null}
      <button className={`mic ${mic}`} disabled={!onMic || state.mic === "off" || state.mic === "connecting"} aria-label={status}
        onClick={holds ? undefined : onMic} onContextMenu={(e) => holds && e.preventDefault()}
        onPointerDown={(e) => { if (holds) { e.currentTarget.setPointerCapture(e.pointerId); voice.press(true); } }}
        onPointerUp={() => voice.press(false)} onPointerCancel={() => voice.press(false)}><Icon size={38} strokeWidth={2.2} aria-hidden /></button>
      <div className="doing">
        <p className="status" role="status">{status}</p>
        <p className="hint">{hint}</p>
        {on && <button className="end-call" onClick={voice.end}>End call</button>}
      </div>
      <form onSubmit={submit}>
        <input id="say" ref={field} aria-label={store ? "Type a question" : "Type the order"} placeholder="Type here" value={text} maxLength={300} autoComplete="off" enterKeyHint="send"
          onChange={(e) => setText(e.target.value)} onKeyDown={(e) => e.key === "Escape" && field.current?.blur()} />
        <button disabled={!ready || !text.trim()} aria-label="Send"><SendHorizontal size={24} aria-hidden /></button>
      </form>
    </footer>
  );
}
