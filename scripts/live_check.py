"""Check a live address: the page, the demo order, a confirm, and that a voice call can start.

    uv run python scripts/live_check.py https://your-app.onrender.com

With DEMO_KEY in the environment it also resets the demo data, before and after. Without it, the order is cancelled and
not confirmed, so the shop stays as it was. The voice call is only asked for, never joined. It prints no keys.
"""
import json
import os
import sys
import time
import urllib.error
import urllib.request

ORDER = "Bhaiya, 2 Maggi, ek doodh, aur woh wala biscuit jo pichli baar liya tha"
failed = 0


def call(base: str, path: str, body: dict | None = None, headers: dict | None = None, timeout: float = 30):
    """(status, data, seconds). Data is a dict for JSON, else the text."""
    data = None if body is None else json.dumps(body).encode()
    request = urllib.request.Request(base + path, data, {"Content-Type": "application/json", "User-Agent": "live-check", **(headers or {})})
    start = time.monotonic()
    try:
        with urllib.request.urlopen(request, timeout=timeout) as r:
            status, text = r.status, r.read().decode()
    except urllib.error.HTTPError as e:
        status, text = e.code, e.read().decode(errors="replace")
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        status, text = 0, str(e)
    try:
        out = json.loads(text)
    except ValueError:
        out = text
    return status, out, time.monotonic() - start


def show(name: str, ok: bool, detail: str) -> bool:
    global failed
    failed += not ok
    print(f"{'PASS' if ok else 'FAIL'}  {name:14} {detail}")
    return ok


def last_bill(turn) -> dict | None:
    bills = [a["payload"]["bill"] for a in turn["actions"] if a["command"] == "bill_updated"] if isinstance(turn, dict) and "actions" in turn else []
    return bills[-1] if bills else None


def main(base: str) -> int:
    key = {"X-Demo-Key": os.environ["DEMO_KEY"]} if os.getenv("DEMO_KEY") else None
    health = None
    for _ in range(40):  # a sleeping server needs about a minute
        status, health, took = call(base, "/healthz", timeout=15)
        if status == 200 and isinstance(health, dict):
            break
        print("      waking up...")
        time.sleep(5)
    if not show("server", isinstance(health, dict) and health.get("ok") is True, f"{took:.1f} s"):
        return 1
    for _ in range(10):
        if health.get("voice") != "retrying":
            break
        time.sleep(3)
        health = call(base, "/healthz")[1]
    show("voice brain", health.get("voice") == "connected", f"voice is {health.get('voice')}")
    status, page, took = call(base, "/")
    show("page", status == 200 and "<div id=\"root\"" in str(page), f"{took:.1f} s")
    status, shop, took = call(base, "/api/bootstrap")
    people = {c["name"]: c["id"] for c in shop.get("customers", [])} if isinstance(shop, dict) else {}
    if not show("shop", "Rohan Sharma" in people, f"{len(people)} customers, {took:.1f} s"):
        return 1
    if key:
        status, _, took = call(base, "/api/reset", {}, key)
        show("reset", status == 200, f"status {status}, {took:.1f} s")
    status, session, _ = call(base, "/api/session", {"customer_id": people["Rohan Sharma"], "lang": "hi"})
    sid = session.get("session_id") if isinstance(session, dict) else None
    status, turn, took = call(base, "/api/turn", {"session_id": sid, "text": ORDER})
    bill = last_bill(turn)
    show("demo order", bool(bill) and bill["total"] == 85, f"₹{bill['total'] if bill else '-'}, {took:.1f} s")
    if key:
        status, turn, took = call(base, "/api/turn", {"session_id": sid, "text": "haan, kar do"})
        done = status == 200 and any(a["command"] == "order_confirmed" for a in turn["actions"])
        show("confirm", done, f"{took:.1f} s")
        call(base, "/api/reset", {}, key)
    else:
        status, _, took = call(base, "/api/turn", {"session_id": sid, "text": "bill cancel kar do"})
        show("cancel", status == 200, f"{took:.1f} s  (set DEMO_KEY to check confirm too)")
    status, session, _ = call(base, "/api/session", {"customer_id": people["Rohan Sharma"], "lang": "hi"})
    status, start, took = call(base, "/api/voice/start", {"session_id": session.get("session_id") if isinstance(session, dict) else None})
    why = f"{took:.1f} s" if status == 200 else f"status {status} {start.get('error') if isinstance(start, dict) else ''}"
    show("voice start", status == 200, why)
    print("\nAll good." if not failed else f"\n{failed} failed.")
    return 1 if failed else 0


if __name__ == "__main__":
    if len(sys.argv) != 2 or not sys.argv[1].startswith("http"):
        sys.exit("usage: uv run python scripts/live_check.py https://your-app.onrender.com")
    sys.exit(main(sys.argv[1].rstrip("/")))
