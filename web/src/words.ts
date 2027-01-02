// The page's own words. "hi" is the Hinglish of the counter, "en" plain English. Buttons are the same in both.
import type { Lang, Mic } from "./state/types";

export const SHOP = "Kirana Saathi";
export const CONFIRM_TEXT = "haan, confirm kar do"; // the Confirm button says this for the customer: docs/VOICE_SPEC.md

const hi = {
  headline: ["बोलिए,", "बिल बन जाएगा"],
  promise: "Talk the way you talk to your shopkeeper. Ananya finds the items, makes the bill and keeps the stock right.",
  emptyBill: "Bill yahan banega",
  tryThis: "Aise boliye",
  examplesRegular: ["Bhaiya, 2 Maggi, ek doodh, aur woh wala biscuit jo pichli baar liya tha", "Maggi kitne ki hai?", "Teen ande aur ek bread"],
  examplesNew: ["2 Maggi aur 1 Parle-G dena", "Doodh hai kya?", "Teen ande aur ek bread"],
  total: "Kul",
  soldOut: "khatam",
  because: (name: string) => `${name} khatam, isliye`,
  waking: "Dukaan khul rahi hai, one minute",
  changed: (total: string) => `Bill badal gaya. Kul ${total}.`,
  cancelled: "Bill cancel ho gaya. Aur kuch chahiye?",
};
const en: typeof hi = {
  headline: ["Say it, and the", "bill is made"],
  promise: "Talk the way you talk to your shopkeeper. Ananya finds the items, makes the bill and keeps the stock right.",
  emptyBill: "Your bill will appear here",
  tryThis: "Try saying",
  examplesRegular: ["Two Maggi, one milk, and the biscuit I took last time", "How much is the Maggi?", "Three eggs and one bread"],
  examplesNew: ["Two Maggi and one Parle-G", "Do you have milk?", "Three eggs and one bread"],
  total: "Total",
  soldOut: "sold out",
  because: (name: string) => `${name} is sold out`,
  waking: "The shop is opening, one minute",
  changed: (total: string) => `The bill changed. Total ${total}.`,
  cancelled: "The bill is cancelled. Anything else?",
};
export const words = (lang: Lang) => (lang === "en" ? en : hi);

/** What the microphone is doing, in words. */
export const MIC: Record<Mic, string> = { off: "Voice is off", ready: "Tap to talk", listening: "Listening", thinking: "One moment", speaking: "Ananya is speaking" };
export const AGENT = "Ananya";

export const rupees = (n: number) =>
  `₹${n.toLocaleString("en-IN", { minimumFractionDigits: Number.isInteger(n) ? 0 : 2, maximumFractionDigits: 2 })}`;
export const firstName = (name: string) => name.split(" ")[0];
export const today = () => new Date().toLocaleDateString("en-IN", { day: "numeric", month: "short", year: "numeric" });
