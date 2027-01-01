import { X } from "lucide-react";
import { type ReactNode, useEffect, useRef } from "react";
import "./Dialog.css";

/** The browser's own dialog: it keeps the focus inside and closes with Escape. */
export function Dialog({ title, drawer, close, children }: { title: string; drawer?: boolean; close: () => void; children: ReactNode }) {
  const box = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const d = box.current!;
    if (!d.open) d.showModal();
    d.querySelector("input")?.focus();
  }, []);
  return (
    <dialog ref={box} className={drawer ? "dialog drawer" : "dialog"} aria-label={title} onClose={close}
      onClick={(e) => e.target === box.current && e.detail > 0 && outside(e, box.current) && close()}>
      <h2>{title}</h2>
      <button className="close" aria-label="Close" onClick={close}><X size={24} aria-hidden /></button>
      {children}
    </dialog>
  );
}

function outside(e: { clientX: number; clientY: number }, box: HTMLElement) {
  const r = box.getBoundingClientRect();
  return e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom;
}
