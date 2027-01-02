import { motion } from "motion/react";
import type { State } from "../state/types";
import "./Calls.css";

/** For the judges: every MCP call as it happens, the newest first. The only place with technical words. */
export function Calls({ calls, count }: { calls: State["calls"]; count: number }) {
  return (
    <aside className="calls" aria-label="MCP calls">
      <strong>{count} MCP {count === 1 ? "call" : "calls"}</strong>
      <ol>
        {calls.slice(-12).reverse().map((c) => (
          <motion.li key={c.id} className={c.ok ? undefined : "bad"} initial={{ opacity: 0 }} animate={{ opacity: 1 }}>
            {c.server}.{c.tool} <i>{c.ms} ms{c.ok ? "" : " failed"}</i>
          </motion.li>
        ))}
      </ol>
    </aside>
  );
}
