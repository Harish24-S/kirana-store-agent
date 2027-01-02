// The call, for the page. Everything about voice is in this folder; the components only show state.voice and state.mic.
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { api } from "../api";
import type { Customer } from "../state/types";
import type { Shop } from "../state/useShop";
import { Call, type VoiceClientSource } from "./call";
import * as settings from "./settings";
import { stamp, tick } from "./sounds";

const HIDDEN = 60_000; // a call in a tab nobody sees ends after this
const ASK_AGAIN = 4000;
const NO_GREETING = 1500; // in a call this long and she has not said a word
const ROOM = matchMedia("(min-width: 901px)"); // a phone has no place for her face

export function useVoice(shop: Shop) {
  const { state, dispatch, link, posting } = shop;
  const now = useRef(state);
  now.current = state;
  const [prefs, setPrefs] = useState(settings.load);
  const [available, setAvailable] = useState(false);
  const [room, setRoom] = useState(ROOM.matches);
  useEffect(() => {
    const see = () => setRoom(ROOM.matches);
    ROOM.addEventListener("change", see);
    return () => ROOM.removeEventListener("change", see);
  }, []);

  const call = useMemo(() => {
    let loading: Promise<void> | null = null;
    const source: VoiceClientSource = async () => {
      loading ??= import("./client").then(({ makeClient }) => { source.now = makeClient(c); });
      await loading.catch((e) => { loading = null; throw e; });
      return source.now!;
    };
    const c: Call = new Call(source, {
      dispatch,
      start: api.voice,
      lang: () => now.current.lang,
      posting: () => posting.current > 0,
    });
    return Object.assign(c, { source, load: () => source().then(() => {}, () => {}) });
  }, [dispatch, posting]);

  // Is there a voice at all? The server may still be connecting it
  const ready = state.ready;
  const told = state.voice.available;
  useEffect(() => {
    if (!ready || available) return;
    if (told) return setAvailable(true);
    let timer = 0;
    const ask = async () => {
      const voice = await api.awake().then((r) => r.voice, () => "off");
      if (voice === "connected") setAvailable(true);
      else if (voice === "retrying") timer = window.setTimeout(ask, ASK_AGAIN);
    };
    void ask();
    return () => clearTimeout(timer);
  }, [ready, told, available]);

  useEffect(() => {
    if (!available) return;
    dispatch({ page: "voice", available: true });
    link.current = call;
    void call.load(); // now, so that a tap on a customer does not wait for it; it also finds a blocked microphone
    call.show();
    return () => { link.current = null; };
  }, [available, call, dispatch, link]);

  // Her face is built on the first screen, where nothing else happens, and a call takes it from there
  const build = available && room && prefs.face && state.view === "counter" && !state.customer;
  useEffect(() => {
    if (build) void call.source().then((c) => now.current.customer || c.buildFace(), () => {});
  }, [build, call]);
  useEffect(() => {
    if (!room || !prefs.face) call.source.now?.dropFace();
  }, [room, prefs.face, call]);

  // Drawing her for the first time holds up the page for 0.2 to 0.4 s. While the call connects that made her first word
  // about 0.6 s later, so she appears when she has begun to speak.
  const calling = state.voice.on;
  const { mic } = state;
  const [met, setMet] = useState(false);
  useEffect(() => {
    if (!calling) return setMet(false);
    if (met || mic === "connecting" || mic === "off") return;
    if (mic === "speaking") return setMet(true);
    const timer = setTimeout(() => setMet(true), NO_GREETING);
    return () => clearTimeout(timer);
  }, [calling, met, mic]);

  const showFace = useCallback((mount: HTMLElement) => {
    let over = false;
    let away = () => {};
    void call.source().then((c) => { if (!over) away = c.showFace(mount, matchMedia("(prefers-reduced-motion: reduce)").matches); }, () => {});
    return () => {
      over = true;
      away();
    };
  }, [call]);

  const choose = useCallback((customer: Customer) => {
    if (now.current.waiting) return;
    const session = shop.choose(customer);
    if (available) void call.start(session, prefs.holdToTalk);
  }, [available, call, prefs.holdToTalk, shop.choose]);

  // Nobody at the counter, or another session: the call is over
  const here = state.customer !== null || state.session !== null;
  useEffect(() => {
    if (!here && call.on) call.end();
  }, [here, call]);

  const lang = useRef(state.lang);
  useEffect(() => {
    if (lang.current !== state.lang) call.restart();
    lang.current = state.lang;
  }, [state.lang, call]);

  useEffect(() => {
    let timer = 0;
    const seen = () => {
      clearTimeout(timer);
      if (document.hidden) timer = window.setTimeout(() => call.end(), HIDDEN);
    };
    const leave = () => call.on && call.end();
    document.addEventListener("visibilitychange", seen);
    window.addEventListener("pagehide", leave);
    return () => {
      clearTimeout(timer);
      document.removeEventListener("visibilitychange", seen);
      window.removeEventListener("pagehide", leave);
    };
  }, [call]);

  // Hold to talk: Space does what the button does, but not while typing
  const { hold, on } = state.voice;
  useEffect(() => {
    if (!hold || !on) return;
    const typing = (e: KeyboardEvent) => (e.target as HTMLElement).matches?.("input, textarea") || !!document.querySelector("dialog[open]");
    const down = (e: KeyboardEvent) => {
      if (e.code !== "Space" || typing(e)) return;
      e.preventDefault();
      if (!e.repeat) call.press(true);
    };
    const up = (e: KeyboardEvent) => {
      if (e.code !== "Space") return;
      if (!typing(e)) e.preventDefault(); // or it would also press the button that has the focus
      call.press(false);
    };
    const away = () => call.press(false);
    window.addEventListener("keydown", down);
    window.addEventListener("keyup", up);
    window.addEventListener("blur", away);
    return () => {
      window.removeEventListener("keydown", down);
      window.removeEventListener("keyup", up);
      window.removeEventListener("blur", away);
    };
  }, [hold, on, call]);

  // A soft tick for each new line, a soft stamp when the order is confirmed
  const lines = state.bill?.lines.length ?? 0;
  const done = state.done !== null;
  const before = useRef({ lines, done });
  useEffect(() => {
    if (available && prefs.sounds) {
      if (done && !before.current.done) stamp();
      else if (lines > before.current.lines) tick();
    }
    before.current = { lines, done };
  }, [lines, done, available, prefs.sounds]);

  const change = (to: Partial<settings.Settings>) => {
    const next = { ...prefs, ...to };
    setPrefs(next);
    settings.save(next);
    if (to.holdToTalk !== undefined && call.on) call.setHold(to.holdToTalk);
  };

  return {
    choose,
    prefs,
    change,
    /** There is room for her face here. */
    room,
    /** She is to be seen now: in a call, unless it is turned off. */
    face: room && prefs.face && calling && met,
    showFace,
    /** The microphone button: starts a call if there is none, then it only mutes. */
    onMic: () => {
      if (call.on) call.toggleMute();
      else if (now.current.session || now.current.view === "store") void call.start(shop.forOwner(), prefs.holdToTalk);
    },
    press: (down: boolean) => call.press(down),
    setHold: (to: boolean) => call.setHold(to),
    end: () => call.end(),
    mics: () => call.mics(),
    useMic: (id: string) => call.useMic(id),
  };
}
export type Voice = ReturnType<typeof useVoice>;
