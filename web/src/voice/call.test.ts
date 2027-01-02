// The call without a browser: a fake client, the real reducer, and time that the test moves.
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import recorded from "../../e2e/recorded.json";
import { ApiError } from "../api";
import { initial, reducer } from "../state/reducer";
import type { Bootstrap, Lang, PageEvent, ScreenAction, State } from "../state/types";
import { Call, type Events, TAIL, type VoiceClient, type VoiceClientSource } from "./call";
import { level, loudness } from "./level";

const fine: Parameters<Events["health"]>[0] = { trouble: null, micOpen: true, weak: false, reconnecting: false };

function counter() {
  let state: State = reducer(initial, { page: "loaded", data: { ...(recorded.bootstrap as Bootstrap), voice: true } });
  const seen: (ScreenAction | PageEvent)[] = [];
  const dispatch = (e: ScreenAction | PageEvent) => { seen.push(e); state = reducer(state, e); };
  const log: string[] = [];
  const fake = {
    openMic: vi.fn(async () => {}),
    connect: vi.fn(async (_: unknown) => {}),
    end: vi.fn(async () => { log.push("end"); }),
    setMic: vi.fn((on: boolean) => void log.push(on ? "mic on" : "mic off")),
    sendText: vi.fn((t: string) => void log.push(`text ${t}`)),
    sendEvent: vi.fn((n: string, p: object) => void log.push(`${n} ${JSON.stringify(p)}`)),
    mics: vi.fn(async () => []), micId: () => "", useMic: vi.fn(),
    buildFace() {}, dropFace() {}, showFace: () => () => {},
  } satisfies VoiceClient;
  const source: VoiceClientSource = async () => (source.now = fake);
  const start = vi.fn(async (_s: string, _l: Lang): Promise<unknown> => ({}));
  const world = { lang: "hi" as Lang, posting: false };
  const call = new Call(source, { dispatch, start, lang: () => world.lang, posting: () => world.posting });
  const say = (who: "agent" | "customer", text: string) => call.command("caption", { who, text });
  dispatch({ page: "opening", customer: state.customers[0] });
  dispatch({ page: "opened", session: "s1" });
  return { call, fake, start, log, seen, say, world, dispatch, get s() { return state; }, get mic() { return state.mic; } };
}
const settle = () => vi.advanceTimersByTimeAsync(0);
async function live(hold = false) {
  const c = counter();
  await c.call.start("s1", hold);
  c.call.health(fine);
  return c;
}

beforeEach(() => void vi.useFakeTimers());
afterEach(() => void vi.useRealTimers());

describe("a call", () => {
  it("connects: the word is there at once, the microphone is asked for before the session is", async () => {
    const c = counter();
    let ready = (_: string) => {};
    void c.call.start(new Promise<string>((r) => { ready = r; }));
    expect(c.mic).toBe("connecting");
    await settle();
    expect(c.fake.openMic).toHaveBeenCalledOnce();
    expect(c.start).not.toHaveBeenCalled();
    ready("s1");
    await settle();
    expect(c.start).toHaveBeenCalledWith("s1", "hi");
    expect([c.mic, c.s.voice.on, c.log]).toEqual(["listening", true, ["mic on"]]);
  });

  it("listens, thinks and speaks", async () => {
    const c = await live();
    const mics: string[] = [];
    for (const step of [c.call.customerStarted, c.call.customerStopped, () => c.say("customer", "do maggi"), () => c.say("agent", "Kul ₹28"), c.call.agentStarted, c.call.agentStopped]) {
      step.call(c.call);
      mics.push(c.mic);
    }
    expect(mics).toEqual(["listening", "thinking", "thinking", "thinking", "speaking", "listening"]);
    expect(c.s.captions.map((x) => x.text)).toEqual(["do maggi", "Kul ₹28"]);
  });

  it("shows the words while they are said, then only the caption", async () => {
    const c = await live();
    c.call.customerStarted();
    c.call.transcript("दो", false);
    expect(c.s.voice.hearing).toBe("दो");
    c.call.transcript("दो मैगी", true);
    c.call.transcript("एक", false);
    expect(c.s.voice.hearing).toBe("दो मैगी एक");
    c.say("customer", "दो मैगी एक दूध");
    c.call.transcript("दो मैगी एक दूध", true); // late
    expect(c.s.voice.hearing).toBe("");
  });

  it("goes back to listening when a sentence was not for her", async () => {
    const c = await live();
    c.call.customerStarted();
    c.call.transcript("मम्मी चलो ना", true);
    c.call.customerStopped();
    await vi.advanceTimersByTimeAsync(2000);
    expect([c.mic, c.s.voice.hearing, c.s.captions]).toEqual(["listening", "", []]);
  });

  it("interrupts: her line fades, her level drops and it listens, in one go", async () => {
    const c = await live();
    c.say("agent", "Kul ₹28, pakka kar doon?");
    c.call.agentStarted();
    c.call.agentLevel(0.5);
    expect(level.agent).toBeGreaterThan(0.6);
    c.call.customerStarted();
    c.call.agentLevel(0.5); // the last of the sound that was under way
    expect([c.mic, c.s.voice.cut, level.agent]).toEqual(["listening", true, 0]);
    c.call.interrupted();
    c.call.customerStopped();
    expect(c.mic).toBe("thinking");
    c.say("customer", "ek aur");
    c.say("agent", "Kul ₹42, pakka kar doon?");
    expect(c.s.voice.cut).toBe(false);
  });

  it("a cough that does not stop her changes nothing for long", async () => {
    const c = await live();
    c.call.agentStarted();
    c.call.customerStarted();
    c.call.customerStopped();
    expect([c.mic, c.s.voice.cut]).toEqual(["speaking", false]);
  });

  it("mutes and unmutes", async () => {
    const c = await live();
    c.call.toggleMute();
    c.call.customerLevel(0.3);
    expect([c.mic, level.customer, c.log.at(-1)]).toEqual(["muted", 0, "mic off"]);
    c.call.toggleMute();
    c.call.customerLevel(0.3);
    expect([c.mic, c.log.at(-1)]).toEqual(["listening", "mic on"]);
    expect(level.customer).toBeGreaterThan(0.6);
  });

  it("ends with everything off", async () => {
    const c = await live();
    c.call.customerLevel(0.3);
    c.call.end();
    await settle();
    expect([c.mic, c.s.voice.on, level.customer, c.log.at(-1)]).toEqual(["ready", false, 0, "end"]);
    c.call.closed(false); // the client tells too
    await settle();
    expect(c.start).toHaveBeenCalledOnce();
  });

  it("a customer who leaves while it connects gets no call", async () => {
    const c = counter();
    let connected = () => {};
    c.fake.connect.mockImplementation(() => new Promise<void>((r) => { connected = r; }));
    void c.call.start("s1");
    await settle();
    c.call.end();
    connected();
    await settle();
    expect([c.mic, c.call.on, c.log]).toEqual(["ready", false, ["mic on", "end"]]);
  });

  it("starts again in the other language with the same session", async () => {
    const c = await live();
    c.world.lang = "en";
    c.call.restart();
    await settle();
    expect(c.start.mock.calls).toEqual([["s1", "hi"], ["s1", "en"]]);
    expect([c.mic, c.log]).toEqual(["listening", ["mic on", "end", "mic on"]]);
  });
});

it("a muted microphone stays muted when the call starts again, but not for the next customer", async () => {
  const c = await live();
  c.call.toggleMute();
  c.call.restart();
  await settle();
  expect([c.mic, c.log]).toEqual(["muted", ["mic on", "mic off", "end", "mic off"]]);
  c.call.closed(false);
  await settle();
  expect(c.mic).toBe("muted");
  c.call.toggleMute();
  expect(c.mic).toBe("listening");
  c.call.toggleMute();
  void c.call.start("s2");
  await settle();
  expect(c.mic).toBe("listening");
});

describe("typing and tapping during a call", () => {
  it("goes to the call, and a typed line is announced and shown once", async () => {
    const c = await live();
    const post = vi.fn();
    c.dispatch({ page: "sending" });
    c.dispatch({ command: "caption", payload: { who: "customer", text: "ruko" } });
    expect(c.call.take({ text: "ruko" }, post)).toBe(true);
    expect(c.call.take({ event: "qty_set", payload: { bill_id: 0, product_id: 1, qty: 1 } }, post)).toBe(true);
    c.say("agent", "Late reply to something else");
    c.say("customer", "ruko");
    c.say("agent", "Ji, boliye.");
    expect(c.log.slice(1)).toEqual(['typed {"text":"ruko"}', "text ruko", 'qty_set {"bill_id":0,"product_id":1,"qty":1}']);
    expect(c.s.captions.filter((x) => x.text === "ruko")).toHaveLength(1);
    expect([c.s.waiting, post.mock.calls.length]).toEqual([null, 0]);
  });

  it("waits while it connects, and uses the HTTP API if that takes long or fails", async () => {
    const c = counter();
    let connected = () => {};
    c.fake.connect.mockImplementation(() => new Promise<void>((r) => { connected = r; }));
    void c.call.start("s1");
    await settle();
    const [first, second] = [vi.fn(), vi.fn()];
    expect(c.call.take({ event: "a", payload: {} }, first)).toBe(true);
    await vi.advanceTimersByTimeAsync(5000);
    expect(first).toHaveBeenCalledOnce();
    expect(c.call.take({ event: "b", payload: {} }, second)).toBe(true);
    connected();
    await settle();
    expect([c.log, second.mock.calls.length]).toEqual([["mic on", "b {}"], 0]);
  });

  it("uses the HTTP API without a call, while the browser asks, and when the line is bad", async () => {
    const c = counter();
    expect(c.call.take({ text: "x" }, vi.fn())).toBe(false);
    c.fake.openMic.mockImplementation(() => new Promise<void>(() => {}));
    void c.call.start("s1");
    await settle();
    expect(c.call.take({ text: "x" }, vi.fn())).toBe(false);
    const d = await live();
    d.call.health({ ...fine, reconnecting: true });
    expect(d.call.take({ text: "x" }, vi.fn())).toBe(false);
    d.call.health(fine);
    d.fake.sendEvent.mockImplementation(() => { throw new Error("not ready"); });
    expect(d.call.take({ text: "x" }, vi.fn())).toBe(false);
  });

  it("counts a tool call once when an HTTP answer brings it too", async () => {
    const c = await live();
    const tool = { server: "billing", tool: "get_bill", ms: 1, ok: true };
    c.world.posting = true;
    c.call.command("tool_called", tool);
    c.world.posting = false;
    c.call.command("tool_called", tool);
    expect(c.s.callCount).toBe(1);
  });
});

describe("when things go wrong", () => {
  it("microphone denied: no call, and it says so", async () => {
    const c = counter();
    c.fake.openMic.mockImplementation(async () => c.call.health({ ...fine, trouble: "blocked", micOpen: false }));
    void c.call.start("s1");
    await settle();
    expect([c.mic, c.s.voice.note, c.s.voice.on, c.start.mock.calls.length]).toEqual(["off", "blocked", false, 0]);
    c.call.permission(true); // allowed in the browser's settings
    expect([c.mic, c.s.voice.note]).toEqual(["ready", null]);
  });

  it("microphone blocked before: known without asking", async () => {
    const c = counter();
    c.call.permission(false);
    expect([c.mic, c.s.voice.note]).toEqual(["off", "blocked"]);
    void c.call.start("s1");
    await settle();
    expect([c.fake.openMic.mock.calls.length, c.start.mock.calls.length, c.s.voice.note]).toEqual([0, 0, "blocked"]);
  });

  it("busy: typing goes on, and it tries again quietly", async () => {
    const c = counter();
    c.start.mockRejectedValueOnce(new ApiError("busy", "")).mockRejectedValueOnce(new ApiError("busy", ""));
    void c.call.start("s1");
    await settle();
    expect([c.mic, c.s.voice.note, c.call.on]).toEqual(["ready", "busy", false]);
    const mics = c.seen.length;
    await vi.advanceTimersByTimeAsync(10_000);
    expect(c.seen.slice(mics).some((e) => "page" in e && e.page === "mic" && e.mic === "connecting")).toBe(false);
    expect([c.s.voice.note, c.start.mock.calls.length]).toEqual(["busy", 2]);
    await vi.advanceTimersByTimeAsync(10_000);
    expect([c.mic, c.s.voice.note]).toEqual(["listening", null]);
  });

  it("does not try again for a customer who has left", async () => {
    const c = counter();
    c.start.mockRejectedValue(new ApiError("busy", ""));
    void c.call.start("s1");
    await settle();
    c.call.end();
    await vi.advanceTimersByTimeAsync(30_000);
    expect(c.start).toHaveBeenCalledOnce();
  });

  it("a lost line: one new call with the same session, then typing", async () => {
    const c = await live();
    c.call.closed(false);
    expect(c.mic).toBe("connecting");
    await settle();
    expect([c.mic, c.start.mock.calls]).toEqual(["listening", [["s1", "hi"], ["s1", "hi"]]]);
    c.call.closed(false);
    await settle();
    expect([c.mic, c.s.voice.note, c.s.session, c.start.mock.calls.length]).toEqual(["ready", "dropped", "s1", 2]);
  });

  it("a line that stays bad for 8 seconds counts as lost", async () => {
    const c = await live();
    c.call.health({ ...fine, reconnecting: true });
    expect(c.mic).toBe("connecting");
    await vi.advanceTimersByTimeAsync(8000);
    expect(c.start).toHaveBeenCalledTimes(2);
  });

  it("she hangs up: no new call", async () => {
    const c = await live();
    c.call.closed(true);
    await vi.advanceTimersByTimeAsync(30_000);
    expect([c.mic, c.s.voice.note, c.start.mock.calls.length]).toEqual(["ready", null, 1]);
  });

  it("weak internet is said and goes again", async () => {
    const c = await live();
    c.call.health({ ...fine, weak: true });
    expect(c.s.voice.weak).toBe(true);
    c.call.health(fine);
    expect(c.s.voice.weak).toBe(false);
  });
});

describe("hold to talk", () => {
  it("is offered when it is noisy, opens only while held, and closes 400 ms later", async () => {
    const c = await live();
    c.call.command("too_noisy", {});
    expect(c.s.voice.noisy).toBe(true);
    c.call.setHold(true);
    expect([c.mic, c.s.voice.hold, c.s.voice.noisy, c.log.at(-1)]).toEqual(["ready", true, false, "mic off"]);
    c.call.press(true);
    expect([c.mic, c.log.at(-1)]).toEqual(["listening", "mic on"]);
    c.call.press(false);
    await vi.advanceTimersByTimeAsync(TAIL - 1);
    expect(c.log.at(-1)).toBe("mic on");
    await vi.advanceTimersByTimeAsync(1);
    expect([c.mic, c.log.at(-1)]).toEqual(["thinking", "mic off"]);
    c.call.agentStarted();
    expect(c.mic).toBe("speaking");
    c.call.command("too_noisy", {});
    expect(c.s.voice.noisy).toBe(false);
    c.call.setHold(false);
    c.call.agentStopped();
    expect([c.mic, c.log.at(-1)]).toEqual(["listening", "mic on"]);
  });

  it("pressed again within the 400 ms, it stays open", async () => {
    const c = await live(true);
    expect(c.log).toEqual(["mic off"]);
    c.call.press(true);
    c.call.press(false);
    await vi.advanceTimersByTimeAsync(200);
    c.call.press(true);
    await vi.advanceTimersByTimeAsync(1000);
    expect([c.mic, c.log.at(-1)]).toEqual(["listening", "mic on"]);
  });

  it("the next customer starts in the normal way", async () => {
    const c = await live();
    c.call.setHold(true);
    c.call.end();
    c.dispatch({ page: "pick_customer" });
    expect(c.s.voice.hold).toBe(false);
    void c.call.start("s2", false);
    await settle();
    expect(c.log.at(-1)).toBe("mic on");
  });
});

it("normal speech moves the garland well, a quiet room hardly", () => {
  expect([0.06, 0.1, 0.3, 0.6].map(loudness).every((l) => l >= 0.58 && l <= 1)).toBe(true);
  expect(loudness(0.008)).toBeLessThan(0.1);
  expect(loudness(0)).toBe(0);
});
