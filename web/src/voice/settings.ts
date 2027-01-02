// Remembered on this device. Storage can be missing or full, and then the page works with what it has.
const KEY = "kirana-voice";
export interface Settings {
  holdToTalk: boolean;
  sounds: boolean;
  face: boolean;
}
const usual: Settings = { holdToTalk: false, sounds: true, face: true };

export function load(): Settings {
  try {
    return { ...usual, ...(JSON.parse(localStorage.getItem(KEY) ?? "{}") as Partial<Settings>) };
  } catch {
    return usual;
  }
}
export function save(s: Settings) {
  try {
    localStorage.setItem(KEY, JSON.stringify(s));
  } catch { /* only not remembered */ }
}
