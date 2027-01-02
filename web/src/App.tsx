import { useEffect } from "react";
import "./App.css";
import { Calls } from "./components/Calls";
import { Composer } from "./components/Composer";
import { Happened } from "./components/Happened";
import { Opening } from "./components/Opening";
import { PackPaint } from "./components/Pack";
import { Parchi } from "./components/Parchi";
import { Picker } from "./components/Picker";
import { Pointer } from "./components/Pointer";
import { Shelf } from "./components/Shelf";
import { StorePage } from "./components/StorePage";
import { Talk } from "./components/Talk";
import { TopBar } from "./components/TopBar";
import { useShop } from "./state/useShop";
import { useVoice } from "./voice/useVoice";

export function App() {
  const shop = useShop();
  const voice = useVoice(shop);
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

  const atDoor = !state.ready || (state.view === "counter" && !state.customer);
  const mic = state.waiting && state.mic !== "connecting" ? "thinking" : state.mic;
  return (
    <div className={atDoor ? "app at-door" : "app"}>
      <PackPaint />
      <TopBar shop={shop} voice={voice} />
      {!state.online && <p className="notice" role="status">No internet right now. What is on the bill is safe.</p>}
      {!state.ready ? (
        <Opening lang={state.lang} waking={state.serverDown} />
      ) : state.view === "store" ? (
        <StorePage shop={shop} mic={mic} voice={voice} />
      ) : !state.customer ? (
        <Picker shop={shop} choose={voice.choose} />
      ) : (
        <main className={state.done ? `counter is-done${state.naming ? " is-naming" : ""}` : `counter${state.bill ? " has-bill" : ""}${state.menu ? " menu-open" : ""}`}>
          <div className="counter-left">
            <div className="stage">
              <Talk shop={shop} mic={mic} voice={voice} />
              <Composer shop={shop} mic={mic} voice={voice} onMic={voice.onMic} />
            </div>
            {state.done ? <Happened shop={shop} /> : <Shelf shop={shop} />}
          </div>
          <Parchi shop={shop} />
        </main>
      )}
      {!atDoor && <Pointer state={state} />}
      {state.showCalls && !atDoor && <Calls calls={state.calls} count={state.callCount} />}
    </div>
  );
}
