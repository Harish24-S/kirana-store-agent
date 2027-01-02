// Two quiet sounds, made here. Short and soft: they must never be loud enough in the microphone to cut her off.
let context: AudioContext | null = null;

/** hz falls to a half while it fades. */
function knock(hz: number, seconds: number, volume: number, wait = 0) {
  try {
    context ??= new AudioContext();
    void context.resume();
    const t = context.currentTime + wait;
    const tone = context.createOscillator();
    const gain = context.createGain();
    tone.type = "sine";
    tone.frequency.setValueAtTime(hz, t);
    tone.frequency.exponentialRampToValueAtTime(hz / 2, t + seconds);
    gain.gain.setValueAtTime(volume, t);
    gain.gain.exponentialRampToValueAtTime(0.0001, t + seconds);
    tone.connect(gain).connect(context.destination);
    tone.start(t);
    tone.stop(t + seconds);
  } catch { /* no sound is fine */ }
}
/** A line is written on the bill. */
export const tick = () => knock(1500, 0.035, 0.035);
/** The order is confirmed. */
export const stamp = () => {
  knock(170, 0.13, 0.11);
  knock(900, 0.03, 0.025);
};
