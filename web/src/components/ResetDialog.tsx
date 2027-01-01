import { type FormEvent, useState } from "react";
import type { Shop } from "../state/useShop";
import { Dialog } from "./Dialog";
import "./ResetDialog.css";

export function ResetDialog({ shop, close }: { shop: Shop; close: () => void }) {
  const [known, setKnown] = useState(shop.hasKey);
  const [key, setKey] = useState("");
  const [busy, setBusy] = useState(false);
  const [wrong, setWrong] = useState<string | null>(null);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    const problem = await shop.reset(known ? undefined : key);
    setBusy(false);
    if (!problem) return close();
    setKnown(false);
    setWrong(problem);
  };
  return (
    <Dialog title="Reset demo" close={close}>
      <form className="reset" onSubmit={submit}>
        <p>Bills, stock and history go back to how they were at the start.</p>
        {!known && (
          <>
            <label htmlFor="demo-key">Demo key</label>
            {/* Not a password field: the browser must not offer to save it. It stays in memory until the page is closed. */}
            <input id="demo-key" value={key} onChange={(e) => setKey(e.target.value)} autoComplete="off" autoCapitalize="off" spellCheck={false} />
          </>
        )}
        {wrong && <p className="wrong" role="alert">{wrong}</p>}
        <button className="primary" disabled={busy || (!known && !key)}>{busy ? "One moment" : "Reset demo"}</button>
      </form>
    </Dialog>
  );
}
