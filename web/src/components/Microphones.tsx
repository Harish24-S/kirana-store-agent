import { Check } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { level } from "../voice/level";
import type { Voice } from "../voice/useVoice";

/** Which microphone she hears, and how loud it is right now. */
export function Microphones({ voice }: { voice: Voice }) {
  const [list, setList] = useState<Awaited<ReturnType<Voice["mics"]>>>({ chosen: "", all: [] });
  const bar = useRef<HTMLElement>(null);

  useEffect(() => {
    let frame = 0;
    let over = false;
    void voice.mics().then((l) => !over && setList(l), () => {});
    const draw = () => {
      if (bar.current) bar.current.style.transform = `scaleX(${level.customer})`;
      frame = requestAnimationFrame(draw);
    };
    draw();
    return () => {
      over = true;
      cancelAnimationFrame(frame);
    };
  }, []);

  if (!list.all.length) return null;
  return (
    <div className="mics" role="radiogroup" aria-label="Microphone">
      {list.all.map((m) => (
        <button key={m.id} role="radio" aria-checked={m.id === list.chosen} onClick={() => { voice.useMic(m.id); setList({ ...list, chosen: m.id }); }}>
          {m.id === list.chosen ? <Check size={20} aria-hidden /> : <i />}<span>{m.label}</span>
          {m.id === list.chosen && <span className="loud" aria-hidden><b ref={bar} /></span>}
        </button>
      ))}
    </div>
  );
}
