"""Counts LLM requests per model over the last 24 hours, so testing never eats the live demo's free-tier quota.

    llm_budget.record(model)       # call right before every request (failed ones count too)
    llm_budget.available(model)    # False once LLM_DAILY_CAP (default 90) requests were made

Stored in data/llm_usage.json as {model: [unix times]}. A demo reset never touches it.
"""
import fcntl
import json
import os
import time
from contextlib import contextmanager
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WINDOW = 24 * 3600


def usage_path() -> Path:
    return Path(os.getenv("LLM_USAGE_FILE") or ROOT / "data" / "llm_usage.json")


def daily_cap() -> int:
    return int(os.getenv("LLM_DAILY_CAP") or 90)


def read_json(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (FileNotFoundError, json.JSONDecodeError):
        return {}


@contextmanager
def edit_json(path: Path):
    """Read, change and write a JSON dict under a lock: the app, a script and Streamlit may all be running."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(f"{path}.lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        data = read_json(path)
        yield data
        tmp = Path(f"{path}.tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        tmp.replace(path)


def _recent(times: list[float]) -> list[float]:
    return [t for t in times if t > time.time() - WINDOW]


def usage() -> dict[str, int]:
    """{model: requests in the last 24 hours}"""
    return {m: len(_recent(times)) for m, times in read_json(usage_path()).items()}


def used(model: str) -> int:
    return usage().get(model, 0)


def left(model: str) -> int:
    return max(0, daily_cap() - used(model))


def available(model: str) -> bool:
    return left(model) > 0


def record(model: str) -> None:
    with edit_json(usage_path()) as data:
        data[model] = [*_recent(data.get(model, [])), time.time()]
