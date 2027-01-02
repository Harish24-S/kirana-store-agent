// What a call is doing, without a browser or a component in it: the tests run it with a fake client.
import { ApiError } from "../api";
import type { Lang, Mic, PageEvent, ScreenAction, VoiceNote } from "../state/types";
import { level, loudness } from "./level";

export type MicTrouble = "blocked" | "blocked-os" | "dismissed" | "in-use" | "missing" | "silent" | "other";
export interface Events {
  command(name: string, payload: unknown): void;
  customerStarted(): void;
  customerStopped(): void;
  transcript(text: string, final: boolean): void;
  agentStarted(): void;
  agentStopped(): void;
  interrupted(): void;
  customerLevel(peak: number): void;
  agentLevel(peak: number): void;
  /** byServer: she hung up. Otherwise the line was lost, or we ended it. */
  closed(byServer: boolean): void;
  health(h: { trouble: MicTrouble | null; micOpen: boolean; weak: boolean; reconnecting: boolean }): void;
  /** Whether the browser lets this page use the microphone at all. */
  permission(allowed: boolean): void;
}
export interface VoiceClient {
  /** Asks for the microphone if the browser has to. */
  openMic(): Promise<void>;
  /** Resolves when she can hear us. */
  connect(params: unknown): Promise<void>;
  end(): Promise<void>;
  setMic(on: boolean): void;
  sendText(text: string): void;
  sendEvent(name: string, payload: object): void;
  mics(): Promise<{ id: string; label: string }[]>;
  micId(): string;
  useMic(id: string): void;
  /** Builds her face before the call, out of sight. dropFace: nobody came. */
  buildFace(): void;
  dropFace(): void;
  /** Draws her into the element and moves her lips with the call. Returns what takes her away. still: only the lips move. */
  showFace(mount: HTMLElement, still: boolean): () => void;
}
interface Shop {
  dispatch(e: ScreenAction | PageEvent): void;
  /** Asks our server for a call. */
  start(session: string, lang: Lang): Promise<unknown>;
  lang(): Lang;
  /** A request to the HTTP API is open. Its answer brings its own tool calls. */
  posting(): boolean;
}
type Item = { text: string } | { event: string; payload: object };

const HEARD_NOTHING = 2000; // after the customer stopped: no caption by then = it was not for her
const REPLY_WITHIN = 12_000;
const SPEAKS_SOON = 1500;
const QUEUE = 5000; // a tap waits this long for the call, then it goes to the HTTP API
const BUSY_AGAIN = 10_000;
const RECONNECT = 8000;
export const TAIL = 400; // after the button is let go: people let go before the last word is out

const NOTE: Record<MicTrouble, VoiceNote> = {
  blocked: "blocked", "blocked-os": "blocked-os", dismissed: "dismissed", "in-use": "in-use", missing: "missing", silent: "silent", other: "no-mic",
};

export class Call implements Events {
  /** asking: for the microphone. connecting: our server and Voqalize. */
  private phase: "idle" | "asking" | "connecting" | "live" = "idle";
  private run = 0; // a new number for every start and end, so that an old one cannot go on
  private session: string | null = null;
  private closing: Promise<unknown> = Promise.resolve();
  private trouble: MicTrouble | null = null;
  private allowed = true;
  private muted = false;
  private hold = false;
  private holding = false;
  private customerTalks = false;
  private agentTalks = false;
  private thinking = false;
  private hears = false; // words of a sentence that is not a caption yet
  private finals: string[] = [];
  private typed: string[] = []; // their captions are on the page already
  private queue: { item: Item; otherwise: () => void }[] = [];
  private reconnecting = false;
  private triedAgain = false;
  private count = 0;
  private timers: Record<string, ReturnType<typeof setTimeout> | undefined> = {};

  constructor(private client: VoiceClientSource, private shop: Shop) {}

  get on() {
    return this.phase !== "idle";
  }
  get live() {
    return this.phase === "live";
  }

  // ---------- start and end ----------

  /** session: may still be on its way, so that the microphone can be asked for in the same tap. */
  async start(session: Promise<string | null> | string, hold = this.hold) {
    this.triedAgain = this.muted = false;
    this.hold = hold;
    this.tell({ hold, noisy: false });
    await this.open(session);
  }

  /** quiet: nothing on the page changes until there is a line. */
  private async open(from: Promise<string | null> | string, quiet = false) {
    const run = this.stop();
    const mine = () => run === this.run;
    const begin = () => {
      this.phase = "asking";
      this.tell({ on: true, note: null });
      this.show();
    };
    if (!quiet) begin();
    try {
      const client = await this.client();
      await this.closing;
      if (!mine()) return;
      const mic = async () => {
        if (this.allowed) await client.openMic().catch(() => {}); // what went wrong comes with health()
        if (!mine()) return false;
        if (!this.allowed) this.trouble ??= "blocked";
        if (!this.trouble || this.trouble === "silent") return true;
        this.fail(NOTE[this.trouble]);
        return false;
      };
      if (!quiet && !(await mic())) return;
      const session = await from;
      if (!mine()) return;
      if (!session) return void this.end();
      this.session = session;
      if (!quiet) this.phase = "connecting";
      const params = await this.shop.start(session, this.shop.lang());
      if (!mine()) return;
      if (quiet) {
        begin();
        if (!(await mic())) return;
        this.phase = "connecting";
      }
      const open = () => !this.hold && !this.muted;
      const before = open();
      client.setMic(before); // before the line is there, so that nothing is heard that should not be
      await client.connect(params);
      if (!mine()) return;
      this.phase = "live";
      if (open() !== before) client.setMic(open()); // changed in the menu meanwhile
      this.show();
      for (const { item, otherwise } of this.queue.splice(0)) if (!this.pass(client, item)) otherwise();
    } catch (e) {
      if (mine()) this.fail(e instanceof ApiError && e.code === "busy" ? "busy" : e instanceof ApiError && e.code === "voice_off" ? "voice-off" : "no-call");
    }
  }

  /** The order goes on by typing. */
  private fail(note: VoiceNote) {
    const session = this.session;
    this.end();
    this.tell({ note });
    if (note === "busy" && session) this.after("busy", BUSY_AGAIN, () => void this.open(session, true));
  }

  /** Cuts the line if there is one. Returns the number of the next run. A muted microphone stays muted in a new call for the same customer. */
  private stop(): number {
    const client = this.ready;
    if (this.on && client) this.closing = this.closing.then(() => client.end()).catch(() => {});
    this.phase = "idle";
    for (const name of Object.keys(this.timers)) clearTimeout(this.timers[name]);
    Object.assign(this, { customerTalks: false, agentTalks: false, thinking: false, hears: false, holding: false, reconnecting: false, finals: [], typed: [] });
    level.customer = level.agent = 0;
    return ++this.run;
  }

  end() {
    const was = this.on;
    this.stop();
    this.flush();
    this.session = null;
    this.muted = false;
    this.tell({ on: false, hearing: "", cut: false, weak: false, noisy: false });
    if (was) this.shop.dispatch({ page: "settled" });
    this.show();
  }

  /** The recogniser listens in the language the call starts in. The bill stays: the session is the same. */
  restart() {
    if (this.session && this.on) void this.open(this.session);
  }

  // ---------- the customer's hands ----------

  toggleMute() {
    if (!this.live || this.hold) return;
    this.muted = !this.muted;
    this.customerTalks = false;
    this.mic(!this.muted);
  }

  setHold(hold: boolean) {
    this.hold = hold;
    this.muted = this.holding = this.customerTalks = false;
    clearTimeout(this.timers.tail);
    this.tell({ hold, noisy: false });
    if (this.live) this.mic(!hold);
  }

  /** Hold to talk: the button or Space is down, or was let go. */
  press(down: boolean) {
    if (!this.live || !this.hold) return;
    clearTimeout(this.timers.tail);
    if (down) {
      this.holding = true;
      this.thinking = false;
      this.mic(true);
    } else if (this.holding) {
      this.after("tail", TAIL, () => {
        this.holding = this.customerTalks = false;
        this.think(HEARD_NOTHING * 2);
        this.mic(false);
      });
    }
  }

  private mic(open: boolean) {
    this.ready?.setMic(open);
    if (!open) level.customer = 0;
    this.show();
  }

  /** Something typed or tapped. True: the call takes it, or runs otherwise() if the line does not come. False: use the HTTP API. */
  take(item: Item, otherwise: () => void): boolean {
    if (this.phase === "connecting") {
      this.queue.push({ item, otherwise });
      if (this.queue.length === 1) this.after("queue", QUEUE, () => this.flush());
      return true;
    }
    return this.live && !this.reconnecting && this.ready !== null && this.pass(this.ready, item);
  }

  async mics() {
    const client = this.ready;
    return client && this.on ? { chosen: client.micId(), all: await client.mics() } : { chosen: "", all: [] };
  }

  useMic(id: string) {
    this.ready?.useMic(id);
  }

  private flush() {
    for (const { otherwise } of this.queue.splice(0)) otherwise();
  }

  private pass(client: VoiceClient, item: Item): boolean {
    try {
      if ("event" in item) client.sendEvent(item.event, item.payload);
      else {
        client.sendEvent("typed", { text: item.text }); // or she might take it for chatter in the shop
        client.sendText(item.text);
        this.typed.push(item.text);
        this.think(REPLY_WITHIN);
        this.show();
      }
      return true;
    } catch {
      return false;
    }
  }

  // ---------- what the call tells ----------

  command(name: string, payload: unknown) {
    if (!this.on) return;
    const action = { command: name, payload, id: `call:${++this.count}` } as ScreenAction;
    if (action.command === "tool_called" && this.shop.posting()) return; // the answer to that request brings it too
    if (action.command === "too_noisy" && this.hold) return;
    if (action.command === "caption" && action.payload.who === "customer") {
      this.hears = false;
      this.finals = [];
      this.think(REPLY_WITHIN);
      const echo = this.typed.indexOf(action.payload.text);
      if (echo >= 0) {
        this.typed.splice(0, echo + 1);
        return;
      }
    }
    this.shop.dispatch(action);
    if (action.command === "caption") {
      if (action.payload.who === "agent") {
        if (this.thinking) this.think(SPEAKS_SOON); // her words are here a moment before her voice
        this.shop.dispatch({ page: "settled" });
      }
      this.show();
    }
  }

  customerStarted() {
    if (!this.live) return;
    this.customerTalks = this.hears = true;
    this.thinking = false;
    this.finals = [];
    if (this.agentTalks) this.cut();
    this.show();
  }

  interrupted() {
    if (!this.live) return;
    if (this.agentTalks) this.cut();
    this.agentTalks = false;
    this.show();
  }

  private cut() {
    level.agent = 0;
    this.tell({ cut: true });
  }

  customerStopped() {
    if (!this.live) return;
    this.customerTalks = false;
    if (this.agentTalks) this.tell({ cut: false }); // it did not stop her
    else this.think(HEARD_NOTHING);
    this.show();
  }

  transcript(text: string, final: boolean) {
    if (!this.live || !this.hears) return;
    if (final) this.finals.push(text.trim());
    this.tell({ hearing: [...this.finals, final ? "" : text.trim()].filter(Boolean).join(" ") });
  }

  agentStarted() {
    if (!this.on) return;
    this.agentTalks = true;
    this.thinking = false;
    this.tell({ cut: false });
    this.show();
  }

  agentStopped() {
    this.agentTalks = false;
    level.agent = 0;
    this.show();
  }

  customerLevel(peak: number) {
    const open = this.live && !this.muted && (!this.hold || this.holding);
    level.customer = open ? loudness(peak) : 0;
  }

  agentLevel(peak: number) {
    level.agent = this.agentTalks && !this.customerTalks ? loudness(peak) : 0;
  }

  closed(byServer: boolean) {
    if (!this.live) return; // we ended it, or connect() fails and tells
    if (byServer || !this.session) return this.end();
    const session = this.session;
    if (this.triedAgain) return this.fail("dropped");
    this.triedAgain = true;
    this.flush();
    this.shop.dispatch({ page: "settled" });
    void this.open(session);
  }

  health(h: Parameters<Events["health"]>[0]) {
    this.trouble = h.trouble;
    if (!this.on) return;
    this.tell({ weak: h.weak });
    if (this.live) {
      this.tell({ note: h.trouble ? NOTE[h.trouble] : null });
      if (h.reconnecting !== this.reconnecting) {
        this.reconnecting = h.reconnecting;
        clearTimeout(this.timers.reconnect);
        if (h.reconnecting) this.after("reconnect", RECONNECT, () => this.closed(false));
      }
    }
    this.show();
  }

  permission(allowed: boolean) {
    this.allowed = allowed;
    if (allowed && this.trouble?.startsWith("blocked")) this.trouble = null;
    if (!this.on) this.tell({ note: allowed ? null : "blocked" });
    this.show();
  }

  // ---------- what the page shows ----------

  private think(ms: number) {
    this.thinking = true;
    this.after("think", ms, () => {
      this.thinking = this.hears = false;
      this.tell({ hearing: "" });
      this.shop.dispatch({ page: "settled" });
      this.show();
    });
  }

  private after(name: string, ms: number, then: () => void) {
    clearTimeout(this.timers[name]);
    this.timers[name] = setTimeout(then, ms);
  }

  private tell(change: Omit<Extract<PageEvent, { page: "voice" }>, "page">) {
    this.shop.dispatch({ page: "voice", ...change });
  }

  private now(): Mic {
    if (!this.on) return this.allowed && !this.trouble?.startsWith("blocked") ? "ready" : "off";
    if (!this.live || this.reconnecting) return "connecting";
    if (this.muted) return "muted";
    if (this.customerTalks || this.holding) return "listening";
    if (this.agentTalks) return "speaking";
    if (this.thinking) return "thinking";
    return this.hold ? "ready" : "listening";
  }

  show() {
    this.shop.dispatch({ page: "mic", mic: this.now() });
  }

  private get ready(): VoiceClient | null {
    return this.client.now ?? null;
  }
}

/** The package loads after the page: now is the client once it is there. */
export type VoiceClientSource = (() => Promise<VoiceClient>) & { now?: VoiceClient };
