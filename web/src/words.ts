// The page's own words. "hi" is the Hinglish of the counter, "en" plain English. Buttons are the same in both.
import type { Lang } from "./state/types";

export const SHOP = "Kirana Saathi";
export const CONFIRM_TEXT = "haan, confirm kar do"; // the Confirm button says this for the customer: docs/VOICE_SPEC.md

const hi = {
  emptyBill: "Bill yahan banega",
  tryThis: "Aise boliye:",
  exampleRegular: "Bhaiya, 2 Maggi, ek doodh, aur woh wala biscuit jo pichli baar liya tha",
  exampleNew: "2 Maggi aur 1 Parle-G dena",
  soldOut: "khatam",
  because: (name: string) => `${name} khatam, isliye`,
  waking: "Dukaan khul rahi hai, one minute",
  changed: (total: string) => `Bill badal gaya. Kul ${total}.`,
  cancelled: "Bill cancel ho gaya. Aur kuch chahiye?",
};
const en: typeof hi = {
  emptyBill: "Your bill will appear here",
  tryThis: "Try saying:",
  exampleRegular: "Two Maggi, one milk, and the biscuit I took last time",
  exampleNew: "Two Maggi and one Parle-G",
  soldOut: "sold out",
  because: (name: string) => `${name} is sold out`,
  waking: "The shop is opening, one minute",
  changed: (total: string) => `The bill changed. Total ${total}.`,
  cancelled: "The bill is cancelled. Anything else?",
};
export const words = (lang: Lang) => (lang === "en" ? en : hi);

/** What the microphone is doing, in words. Only "off" and "thinking" happen until voice is built. */
export const MIC = { off: "Voice is off", ready: "Tap to talk", listening: "Listening", thinking: "One moment", speaking: "Speaking" };
export type Mic = keyof typeof MIC;

export const rupees = (n: number) =>
  `₹${n.toLocaleString("en-IN", { minimumFractionDigits: Number.isInteger(n) ? 0 : 2, maximumFractionDigits: 2 })}`;
export const firstName = (name: string) => name.split(" ")[0];
export const today = () => new Date().toLocaleDateString("en-IN", { day: "numeric", month: "short", year: "numeric" });
