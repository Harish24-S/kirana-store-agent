// The page's own words. "hi" is the Hinglish of the counter, "en" plain English. Buttons are the same in both.
import type { Lang, Mic, VoiceNote } from "./state/types";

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
  seeAll: (n: number) => `Poora saamaan dekhein (${n})`,
  closeMenu: "Band karein",
  showBill: (total: string) => `Bill dekhein ${total}`,
  because: (name: string) => `${name} khatam, isliye`,
  waking: "Dukaan khul rahi hai, one minute",
  changed: (total: string) => `Bill badal gaya. Kul ${total}.`,
  cancelled: "Bill cancel ho gaya. Aur kuch chahiye?",
  askShop: "Dukaan ke baare mein poochiye",
  examplesOwner: ["Aaj kitna bika?", "Kya khatam ho raha hai?", "Log kya maang rahe hain?"],
  noisy: "Bahut shor hai? Button daba kar boliye",
  name: {
    ask: () => "Naam bata dijiye, agli baar yaad rakhoongi",
    check: (name: string) => `${name} ji, sahi hai?`,
    known: (name: string) => `Ek ${name} pehle aa chuke hain. Aap wahi hain?`,
    full: () => "Poora naam bataiye",
    type: () => "Naam yahan likh dijiye",
  },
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
  seeAll: (n: number) => `See all ${n} items`,
  closeMenu: "Close",
  showBill: (total: string) => `Show bill ${total}`,
  because: (name: string) => `${name} is sold out`,
  waking: "The shop is opening, one minute",
  changed: (total: string) => `The bill changed. Total ${total}.`,
  cancelled: "The bill is cancelled. Anything else?",
  askShop: "Ask me about the shop",
  examplesOwner: ["How much did we sell today?", "What is running out?", "What are customers asking for?"],
  noisy: "Too noisy? Hold the button while you talk",
  name: {
    ask: () => "Tell me your name and I'll remember you next time",
    check: (name: string) => `${name}, is that right?`,
    known: (name: string) => `We know one ${name} already. Is that you?`,
    full: () => "Please tell me your full name",
    type: () => "Please type your name here",
  },
};
export const words = (lang: Lang) => (lang === "en" ? en : hi);

/** What the microphone is doing, in words. */
export const MIC: Record<Mic, string> = {
  off: "Voice is off", ready: "Tap to talk", connecting: "Connecting", listening: "Listening", thinking: "One moment", speaking: "Ananya is speaking", muted: "Mic is off",
};
export const HOLD = "Hold to talk";
export const SHOW_FACE = "Show Ananya";
export const WEAK = "Weak internet. Try a phone hotspot.";
export const NOTES: Record<VoiceNote, string> = {
  blocked: "The microphone is blocked. Click the icon left of the web address and allow it, or type here.",
  "blocked-os": "This computer blocks the microphone. Allow the browser in its privacy settings, or type here.",
  dismissed: "Tap the button and allow the microphone, or type here.",
  "in-use": "Another app is using the microphone. Close it, or type here.",
  missing: "No microphone found. Plug one in, or type here.",
  silent: "Nothing comes from the microphone. Is it muted?",
  "no-mic": "The microphone did not start. Tap the button to try again, or type here.",
  busy: "Voice is in use right now. Type your order, it works the same.",
  "voice-off": "Voice is off right now. Type your order, it works the same.",
  "no-call": "The call did not start. Type your order, or tap the button to try again.",
  dropped: "The call was lost. The bill is safe: type, or tap the button to talk again.",
};
/** "How is this calculated?" on the store page. The rules are in common/report.py. */
export const HOW = {
  total: ["Today's sales", "The totals of today's confirmed bills, added up. Open and cancelled bills do not count. The change compares with yesterday up to this time of day."],
  bills: ["Bills today", "How many bills were confirmed today. The change compares with yesterday up to this time of day."],
  average_bill: ["Average bill", "Today's sales divided by the number of bills today. The change compares with yesterday up to this time of day."],
  items_sold: ["Items sold", "Every pack on today's confirmed bills. Two packs of Maggi count as two. The change compares with yesterday up to this time of day."],
  daily: ["Last 14 days", "The confirmed bills of each day, added up. Today is not over yet, so its bar still grows."],
  order: ["What to order", "A product is here when none is left, when it is at its reorder level or under it, or when it lasts less than 3 days. Days left is the stock divided by the average sold per day in the last 14 full days."],
  missed: ["Lost sales", "Each time somebody asked for a product that was out of stock, in the last 7 days with today. The amount counts one pack at today's price for each request. Things the shop does not keep have no price, so only the number of requests is shown."],
  due: ["Customers due today", "Customers who bought the same thing on this weekday at least 3 times."],
  products: ["Products", "Sales by category cover the last 30 days, the top 5 the last 7 days, both with today. Stock value is the selling price times the stock of every product. Sold per day is the average of the last 14 full days."],
  customers: ["Customers", "A visit is one confirmed bill. Total spend adds up all of them. Usual items are the three bought on the most days."],
} satisfies Record<string, [string, string]>;
export const AGENT = "Ananya";

export const rupees = (n: number) =>
  `₹${n.toLocaleString("en-IN", { minimumFractionDigits: Number.isInteger(n) ? 0 : 2, maximumFractionDigits: 2 })}`;
/** "S. Kumar" has no first name to call, so that is said whole, as she does. */
export const firstName = (name: string) => {
  const first = name.split(" ")[0];
  return first.includes(".") || first.length < 2 ? name : first;
};
export const today = () => new Date().toLocaleDateString("en-IN", { day: "numeric", month: "short", year: "numeric" });
