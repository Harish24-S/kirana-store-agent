import { useState } from "react";
import { HOW } from "../words";
import { Dialog } from "./Dialog";

/** The rule behind a number. */
export function How({ of }: { of: keyof typeof HOW }) {
  const [open, setOpen] = useState(false);
  const [title, text] = HOW[of];
  return (
    <>
      <button className="how" aria-label={`How is this calculated? ${title}`} onClick={() => setOpen(true)}>How is this calculated?</button>
      {open && <Dialog title={title} close={() => setOpen(false)}><p className="rule">{text}</p></Dialog>}
    </>
  );
}
