import { device } from "./device";
import type { Bootstrap, Lang, ScreenAction, Store } from "./state/types";

export const TURN_TIMEOUT = 30_000;

/** code: the server's own (docs in server/main.py), or "down" (no answer from it), "offline", "timeout". */
export class ApiError extends Error {
  constructor(public code: string, message: string) {
    super(message);
  }
}

async function call<T>(path: string, body?: object, headers: Record<string, string> = {}, timeout = TURN_TIMEOUT): Promise<T> {
  let response: Response;
  let data: unknown;
  try {
    response = await fetch(path, {
      method: body ? "POST" : "GET",
      headers: body ? { "Content-Type": "application/json", ...headers } : headers,
      body: body && JSON.stringify(body),
      signal: AbortSignal.timeout(timeout),
    });
    data = await response.json().catch(() => null);
  } catch (e) {
    if ((e as Error).name === "TimeoutError") throw new ApiError("timeout", "This is taking too long. Please try again.");
    if (!navigator.onLine) throw new ApiError("offline", "There is no internet. Please try again when it is back.");
    throw new ApiError("down", "That did not go through. Please try again.");
  }
  if (response.ok && data) return data as T;
  const error = data as { error?: string; message?: string } | null;
  // Anything but our own error format comes from whatever stands in front of a server that is still starting
  if (!error?.error) throw new ApiError("down", "That did not go through. Please try again.");
  throw new ApiError(error.error, error.message ?? "Something went wrong. Please try again.");
}

interface Answer {
  actions: ScreenAction[];
}

export const api = {
  awake: () => call<{ ok: boolean; voice: string }>("/healthz", undefined, {}, 2500),
  bootstrap: () => call<Bootstrap>("/api/bootstrap", undefined, { "X-Device": device() }),
  session: (customer_id: number, lang: Lang) => call<Answer & { session_id: string }>("/api/session", { customer_id, lang }, { "X-Device": device() }),
  turn: (session_id: string, text: string) => call<Answer>("/api/turn", { session_id, text }),
  tap: (session_id: string, event: string, payload: object) => call<Answer>("/api/tap", { session_id, event, payload }),
  voice: (session_id: string, lang: Lang) => call<unknown>("/api/voice/start", { session_id, lang }),
  store: () => call<Store>("/api/store", undefined, { "X-Device": device() }),
  sent: (draft_id: number, session_id: string | null) => call<Answer>("/api/store/sent", { draft_id, ...(session_id && { session_id }) }),
  reset: (key: string) => call<{ ok: boolean }>("/api/reset", {}, { "X-Demo-Key": key }),
};
