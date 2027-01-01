import { useEffect } from "react";
import "./App.css";
import { BillActions } from "./components/BillActions";
import { Calls } from "./components/Calls";
import { Dock } from "./components/Dock";
import { Opening } from "./components/Opening";
import { Parchi } from "./components/Parchi";
import { Picker } from "./components/Picker";
import { Shelf } from "./components/Shelf";
import { Stage } from "./components/Stage";
import { StorePage } from "./components/StorePage";
import { TopBar } from "./components/TopBar";
import { boardsOf } from "./goods";
import { useShop } from "./state/useShop";

export function App() {
  const shop = useShop();
  const { state, dispatch } = shop;

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const typing = (e.target as HTMLElement).matches?.("input, textarea") || document.querySelector("dialog[open]");
      if (e.key.toLowerCase() !== "m" || typing || e.metaKey || e.ctrlKey || e.altKey || e.repeat) return;
      dispatch({ page: "calls", show: !state.showCalls });
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [dispatch, state.showCalls]);

  const atCounter = state.ready && state.view === "counter" && state.customer;
  return (
    <div className="app">
      <TopBar shop={shop} />
      {!state.online && <p className="notice" role="status">No internet right now. What is on the bill is safe.</p>}
      {!state.ready ? (
        <Opening lang={state.lang} waking={state.serverDown} />
      ) : state.view === "store" ? (
        <StorePage />
      ) : !state.customer ? (
        <Picker shop={shop} />
      ) : (
        <main className={state.done ? "counter is-done" : "counter"}>
          <div className="counter-left">
            <Stage shop={shop} />
            <Shelf boards={boardsOf(state.products)} focus={state.focus} lang={state.lang} />
            {state.showCalls && <Calls calls={state.calls} count={state.callCount} />}
          </div>
          <div className="counter-right">
            <Parchi shop={shop} />
            <BillActions shop={shop} />
          </div>
        </main>
      )}
      {atCounter && <Dock shop={shop} />}
    </div>
  );
}
