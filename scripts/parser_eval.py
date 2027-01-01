"""Check the turn parser against the REAL models: 20 sentences, one request each, then accuracy and speed.
This spends free-tier requests (docs/VOICE_SPEC.md, hard rule 9): run it once, and only when asked to.

Usage: uv run python scripts/parser_eval.py --dry-run      how many requests it would use; makes none
       uv run python scripts/parser_eval.py                all 20 (about 2.5 minutes: 7 s apart, the limit is 10 a minute)
       uv run python scripts/parser_eval.py --only 3,12    just these sentences
"""
import argparse
import asyncio
import os
import statistics
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from agent import llm_budget  # noqa: E402
from agent.parser import Parser, quick_parse  # noqa: E402
from budget import print_budget  # noqa: E402

PAUSE = 7  # seconds between requests
BILL = ["Maggi 2-Minute Noodles 70g", "Mother Dairy Toned Milk 500ml", "Britannia Good Day Cashew 75g"]


def i(say, qty=1, action="add", unit=None, ref=None):
    return (say, qty, unit, action, ref)


CASES = [  # sentence, open bill, intent (order and change are the same when something is only added), lang, items or store topic
    ("Bhaiya, 2 Maggi, ek doodh, aur woh wala biscuit jo pichli baar liya tha", [], "order", "hi",
     [i("maggi", 2), i("doodh"), i("biscuit", ref="last_time")]),
    ("भैया दो मैगी एक दूध और वो वाला बिस्किट जो पिछली बार लिया था", [], "order", "hi",
     [i("maggi", 2), i("doodh"), i("biscuit", ref="last_time")]),
    ("do maggi kar do", [], "order", "hi", [i("maggi", 2)]),
    ("ek darjan ande dena", [], "order", "hi", [i("ande", 1, unit="dozen")]),
    ("aadha kilo cheeni aur ek chai patti", [], "order", "hi", [i("cheeni", 0.5, unit="kg"), i("chai patti")]),
    ("आधा किलो चीनी और दो ब्रेड दे दो", [], "order", "hi", [i("cheeni", 0.5, unit="kg"), i("bread", 2)]),
    ("I want two Maggi and one brown bread please", [], "order", "en", [i("maggi", 2), i("brown bread")]),
    ("mujhe teen parle g aur ek lux sabun chahiye", [], "order", "hi", [i("parle g", 3), i("lux sabun")]),
    ("ek paneer aur do amul doodh", [], "order", "hi", [i("paneer"), i("amul doodh", 2)]),
    ("jo hamesha leta hoon wahi doodh de do", [], "order", "hi", [i("doodh", ref="usual")]),
    ("पाँच किलो आटा और एक लीटर तेल", [], "order", "hi", [i("atta", 5, unit="kg"), i("tel", 1, unit="l")]),
    ("biscuit hata do", BILL, "change", "hi", [i("biscuit", 0, "remove")]),
    ("बिस्किट रहने दो और एक मैगी और दे दो", BILL, "change", "hi", [i("biscuit", 0, "remove"), i("maggi")]),
    ("doodh do kar do", BILL, "change", "hi", [i("doodh", 2, "set")]),
    ("haan, ek aur doodh", BILL, "change", "hi", [i("doodh")]),
    ("make the Maggi three", BILL, "change", "en", [i("maggi", 3, "set")]),
    ("aaj kitni bikri hui", [], "store", "hi", "sales"),
    ("कौन सा सामान खत्म होने वाला है", [], "store", "hi", "low_stock"),
    ("which customers are due today", [], "store", "en", "due_today"),
    ("bhaiya aaj garmi bahut hai na", [], "other", "hi", []),
]


def same_word(a: str, b: str) -> bool:
    return a == b or b in {"ande": ["anda", "eggs"], "atta": ["aata"], "parle g": ["parle-g"], "cheeni": ["chini"]}.get(a, [])


def check(turn, intent, lang, want) -> bool:
    only_adds = bool(turn.items) and all(x.action == "add" for x in turn.items)
    if turn.lang != lang or not (turn.intent == intent or (only_adds and {turn.intent, intent} == {"order", "change"})):
        return False
    if isinstance(want, str):
        return turn.store_topic == want
    return len(turn.items) == len(want) and all(
        same_word(w[0], x.say) and w[1:] == (x.qty, x.unit, x.action, x.ref) for w, x in zip(want, turn.items))


def show(turn) -> str:
    items = ", ".join(" ".join(str(v) for v in (x.qty, x.unit, x.say, x.action if x.action != "add" else None, x.ref) if v is not None)
                      for x in turn.items)
    return f"{turn.intent}/{turn.lang} {turn.store_topic or items}"


async def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--only", help="sentence numbers, e.g. 3,12")
    args = ap.parse_args()
    numbers = [int(n) for n in args.only.split(",")] if args.only else range(1, len(CASES) + 1)
    cases = [(n, *CASES[n - 1]) for n in numbers]
    os.environ["PARSER_MODE"] = "auto"
    parser = Parser()
    cached = llm_budget.read_json(parser.cache_path())
    new = [c for c in cases if quick_parse(c[1]) is None and parser.cache_key(c[1], c[2]) not in cached]
    print(f"This run uses {len(new)} real requests (more only if a model fails and the next one is asked).")
    print_budget()
    if args.dry_run:
        return 0

    good, times, tokens = 0, [], []
    for k, (n, text, bill, intent, lang, want) in enumerate(cases):
        r = await parser.parse(text, bill)
        ok = r.source != "fallback" and check(r.turn, intent, lang, want)
        good += ok
        if r.source == "llm":
            times.append(r.ms)
            tokens.append((r.tokens["prompt"], r.tokens["completion"]))
        want_s = want if isinstance(want, str) else ", ".join(" ".join(str(v) for v in (q, u, s, a if a != "add" else None, f) if v is not None)
                                                              for s, q, u, a, f in want)
        print(f"\n{n:>2} {'ok  ' if ok else 'FAIL'} {text}\n     expected {intent}/{lang} {want_s}\n     got      {show(r.turn)}"
              f"\n     {r.model or r.source}  {r.ms} ms  {r.tokens}", flush=True)
        for e in r.errors:
            print(f"     error: {e}")
        if r.source in ("llm", "fallback") and k < len(cases) - 1:
            await asyncio.sleep(PAUSE)
    print(f"\nAccuracy {good}/{len(cases)} = {good / len(cases):.0%}")
    if times:
        print(f"Median {statistics.median(times):.0f} ms, slowest {max(times)} ms")
        print(f"Tokens per call: {statistics.mean(p for p, _ in tokens):.0f} prompt + {statistics.mean(c for _, c in tokens):.0f} completion")
    print_budget()
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
