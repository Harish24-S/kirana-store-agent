"""End-to-end CLI demo: reset DB, then Rohan orders (LLM agent loop) and confirms (host workflow).

Usage: uv run python scripts/cli_demo.py
"""
import asyncio
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

from seed import seed  # noqa: E402
from agent.host import KiranaAgent  # noqa: E402

TURNS = [
    "Bhaiya, 2 Maggi, ek doodh, aur woh wala biscuit jo pichli baar liya tha",
    "haan bhaiya, kar do",
]
PAUSE = 10  # seconds between turns, like a real customer
CONTEXT = {"customer": {"id": 1, "name": "Rohan Sharma"}, "weekday": "Sunday"}


def print_trace(trace: list):
    print(f"  {'#':>2}  {'mode':<9}{'server':<16}{'tool':<24}{'ms':>5}  {'model':<22} args -> result")
    for i, t in enumerate(trace, 1):
        args = json.dumps(t["args"], ensure_ascii=False)
        print(f"  {i:>2}  {t['mode']:<9}{t['server']:<16}{t['tool']:<24}{t['ms']:>5}  {(t['model'] or '-'):<22} {args[:70]}")
        print(f"      -> {t['result_preview'][:150]}")


async def main():
    seed(reset=True)
    messages, pending = [], None
    total_tokens = total_llm = total_mcp = 0
    async with KiranaAgent() as agent:
        for i, text in enumerate(TURNS):
            if i:
                await asyncio.sleep(PAUSE)
            messages.append({"role": "user", "content": text})
            reply, trace, pending = await agent.run_turn(messages, {**CONTEXT, "pending_bill_id": pending})
            messages.append({"role": "assistant", "content": reply})
            s = agent.last_stats
            total_tokens += s["tokens"]["total"]
            total_llm += s["llm_calls"]
            total_mcp += s["mcp_calls"]
            print("\n" + "=" * 100)
            print(f"ROHAN: {text}\n\nBHAIYA:\n{reply}\n")
            print_trace(trace)
            print(f"\n  mode={s['mode']} models_used={s['models_used'] or '-'} llm_calls={s['llm_calls']} "
                  f"mcp_calls={s['mcp_calls']} rounds={s['rounds']} fallback={s['fallback_used']} "
                  f"tokens={s['tokens']} pending_bill_id={pending}")
            for e in s["errors"]:
                print(f"  error: {e}")
    print(f"\nTOTAL: llm_calls={total_llm} mcp_calls={total_mcp} tokens={total_tokens}")


if __name__ == "__main__":
    asyncio.run(main())
