import { MessageCircle } from "lucide-react";
import type { ReactNode } from "react";
import type { Reorder } from "../state/types";
import "./Message.css";

/** What is in the green bubble of a reorder message. children: the words on the WhatsApp button; without them there is none. */
export function Message({ reorder, children }: { reorder: Pick<Reorder, "supplier" | "message" | "wa_link">; children?: ReactNode }) {
  return (
    <>
      <strong>{reorder.supplier}</strong>
      <p>{reorder.message}</p>
      {children && <a href={reorder.wa_link} target="_blank" rel="noopener noreferrer"><MessageCircle size={20} aria-hidden /><b>{children}</b></a>}
    </>
  );
}
