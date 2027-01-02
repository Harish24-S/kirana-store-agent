import { useEffect, useState } from "react";
import type { Lang } from "../state/types";
import { words } from "../words";
import { Silk } from "./Silk";
import "./Opening.css";

/** Before the shop's data is here. Nothing at all for the first moment, so a fast start does not flicker. */
export function Opening({ lang, waking }: { lang: Lang; waking: boolean }) {
  const [late, setLate] = useState(false);
  useEffect(() => {
    const timer = setTimeout(() => setLate(true), 500);
    return () => clearTimeout(timer);
  }, []);
  if (!late && !waking) return <main aria-busy="true" />;
  return (
    <main className="opening" aria-busy="true">
      <Silk mic="connecting" at={0.34} room={0.6} />
      <div role="status">
        <h2>{waking ? words(lang).waking : "Opening the shop"}</h2>
        {waking && <p>This page carries on by itself.</p>}
      </div>
    </main>
  );
}
