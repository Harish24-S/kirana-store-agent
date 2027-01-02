import { useEffect, useRef } from "react";
import "./Face.css";

/** Ananya, while a call is on. She is drawn from the call itself, by @voqalize/avatar.
 *  drawn: whether there really is a face. Until then, and if it never comes, the panel looks as it does without one. */
export function Face({ show, drawn }: { show: (mount: HTMLElement) => () => void; drawn: (yes: boolean) => void }) {
  const box = useRef<HTMLDivElement>(null);

  useEffect(() => {
    // The package does not tell. Without WebGL 2, or when it loses it, it adds a grey tile with a message beside its canvas,
    // and before the first frame the canvas is hidden. So: a face is one visible canvas, alone.
    const look = () => {
      const canvas = box.current!.firstElementChild as HTMLElement | null;
      drawn(box.current!.childElementCount === 1 && canvas!.tagName === "CANVAS" && canvas!.style.visibility !== "hidden" && canvas!.style.display !== "none");
    };
    const see = new MutationObserver(look);
    see.observe(box.current!, { childList: true, subtree: true, attributes: true, attributeFilter: ["style"] });
    const away = show(box.current!);
    return () => {
      see.disconnect();
      away();
      drawn(false);
    };
  }, [show, drawn]);

  return <div className="face" ref={box} aria-hidden />;
}
