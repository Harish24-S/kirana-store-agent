// The only file that knows the voice packages and the avatar. It loads on its own, after the page. Everything else talks to VoiceClient.
import { PipecatClient, RTVIEvent } from "@pipecat-ai/client-js";
import { createAvatar, type PreloadedAvatar, preloadAvatar, unloadAvatar } from "@voqalize/avatar";
import { type CaptureHealth, createVoqalizeTransport, VoqalizeMediaManager } from "@voqalize/client-transport";
import type { Events, MicTrouble, VoiceClient } from "./call";

/** The character made for the voice aurivox-1/ananya (suggestedVoices in listCharacters()). */
const CHARACTER = "ananya";

function troubleOf(mic: CaptureHealth): MicTrouble | null {
  if (mic.state !== "failed" && mic.state !== "degraded") return null;
  switch (mic.problem.code) {
    case "blocked": return mic.problem.by === "os" ? "blocked-os" : "blocked";
    case "prompt-dismissed": return "dismissed";
    case "already-in-use":
    case "interrupted": return "in-use";
    case "not-found": return "missing";
    case "no-signal": return "silent";
    default: return "other";
  }
}

export function makeClient(on: Events): VoiceClient {
  const media = new VoqalizeMediaManager();
  const client = new PipecatClient({ transport: createVoqalizeTransport({ mediaManager: media }), enableMic: true, enableCam: false });
  const speaker = new Audio();
  speaker.autoplay = true;
  media.bindOutputElement(speaker);
  let byServer = false;
  let built: PreloadedAvatar | null = null;

  client.on(RTVIEvent.UICommand, ({ command, payload }) => on.command(command, payload));
  client.on(RTVIEvent.UserStartedSpeaking, () => on.customerStarted());
  client.on(RTVIEvent.UserStoppedSpeaking, () => on.customerStopped());
  client.on(RTVIEvent.UserTranscript, ({ text, final }) => on.transcript(text, final));
  client.on(RTVIEvent.BotStartedSpeaking, () => on.agentStarted());
  client.on(RTVIEvent.BotStoppedSpeaking, () => on.agentStopped());
  client.on(RTVIEvent.BotInterrupted, () => on.interrupted());
  client.on(RTVIEvent.LocalAudioLevel, (peak) => on.customerLevel(peak));
  client.on(RTVIEvent.BotDisconnected, () => { byServer = true; });
  client.on(RTVIEvent.Disconnected, () => on.closed(byServer));
  client.on(RTVIEvent.TrackStarted, (track, who) => {
    if (who?.local || track.kind !== "audio") return;
    speaker.srcObject = new MediaStream([track]);
    void speaker.play().catch(() => {}); // the media manager plays it at the next tap
    listen(track);
  });
  media.onCallHealthChanged(({ mic, connection }) =>
    on.health({ trouble: troubleOf(mic), micOpen: mic.state === "live", weak: connection.uplink === "poor" || connection.uplink === "bad", reconnecting: connection.state === "reconnecting" }));

  // Before a call the health report does not know that the microphone is already blocked, so ask the browser
  void navigator.permissions?.query({ name: "microphone" as PermissionName }).then((p) => {
    const tell = () => on.permission(p.state !== "denied");
    tell();
    p.addEventListener("change", tell);
  }, () => {});

  // This transport never sends RemoteAudioLevel (only Daily's media manager does), so her voice is measured here
  let context: AudioContext | null = null;
  let meter = 0;
  const quiet = () => {
    clearInterval(meter);
    void context?.close().catch(() => {});
    context = null;
  };
  function listen(track: MediaStreamTrack) {
    quiet();
    context = new AudioContext();
    const analyser = context.createAnalyser();
    analyser.fftSize = 2048;
    context.createMediaStreamSource(new MediaStream([track])).connect(analyser);
    const wave = new Float32Array(analyser.fftSize);
    meter = window.setInterval(() => {
      analyser.getFloatTimeDomainData(wave);
      on.agentLevel(wave.reduce((most, x) => Math.max(most, Math.abs(x)), 0));
    }, 50);
  }

  return {
    openMic: () => client.initDevices(),
    async connect(params) {
      byServer = false;
      const p = params as { webrtc_request_params: { headers: Record<string, string> } };
      // Without a real Headers object, connect fails with a TypeError that never mentions headers
      await client.connect({ ...p, webrtc_request_params: { ...p.webrtc_request_params, headers: new Headers(p.webrtc_request_params.headers) } });
    },
    async end() {
      quiet();
      try {
        if (client.connected) client.disconnectBot();
      } catch { /* the line is already gone */ }
      await client.disconnect().catch(() => {});
      await media.disconnect(); // also when there was no call yet: the microphone light goes off
      speaker.srcObject = null;
    },
    setMic: (on) => client.enableMic(on),
    sendText: (text) => void client.sendText(text),
    sendEvent: (name, payload) => client.sendUIEvent(name, payload),
    async mics() {
      const all = await client.getAllMics();
      return all.filter((m) => m.deviceId && m.label).map((m) => ({ id: m.deviceId, label: m.label }));
    },
    micId: () => (client.selectedMic as Partial<MediaDeviceInfo>).deviceId ?? "",
    useMic: (id) => client.updateMic(id),
    buildFace() {
      built = preloadAvatar(CHARACTER);
      built.ready.catch(() => {}); // no face, and the call goes on without one
    },
    dropFace() {
      if (built) unloadAvatar(built); // does nothing once a call has taken it
      built = null;
    },
    showFace(mount, still) {
      const face = createAvatar({ mount, client, character: CHARACTER, ...(still && { motionGain: 0, gestureGain: 0 }) });
      return () => face.destroy();
    },
  };
}
