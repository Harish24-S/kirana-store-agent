"""Print LLM requests used and left per model over the last 24 hours. Makes no requests.

Usage: uv run python scripts/budget.py
"""
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from agent import llm_budget  # noqa: E402
from common import db  # noqa: E402,F401  (loads .env)


def print_budget() -> None:
    names = ",".join(os.getenv(k, "") for k in ("PARSER_MODELS", "GROQ_MODELS", "FALLBACK_MODEL")).split(",")
    models = dict.fromkeys([n.strip() for n in names if n.strip()] + list(llm_budget.usage()))
    print(f"{'model':<32}{'used':>6}{'left':>6}   (last 24 h, cap {llm_budget.daily_cap()} per model)")
    for m in models:
        print(f"{m:<32}{llm_budget.used(m):>6}{llm_budget.left(m):>6}")


if __name__ == "__main__":
    print_budget()
