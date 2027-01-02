// A random token that stays in this browser. On a public link (NEW_CUSTOMERS=private) a name given here is shown only here.
const KEY = "kirana-device";
let token = "";

export function device(): string {
  if (token) return token;
  try {
    token = localStorage.getItem(KEY) ?? "";
  } catch {
    // storage is blocked: the token lasts as long as this page
  }
  if (!/^[\w-]{16,64}$/.test(token)) {
    token = [...crypto.getRandomValues(new Uint8Array(16))].map((b) => b.toString(16).padStart(2, "0")).join("");
    try {
      localStorage.setItem(KEY, token);
    } catch {
      // the same
    }
  }
  return token;
}
