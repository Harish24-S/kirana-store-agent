"""Connect the voice brain to Voqalize from this computer, to talk to it in the Voqalize Playground. Stop with Ctrl+C.

Usage: uv run python voice/run_local.py

Needs VOQALIZE_AGENT_ID, VOQALIZE_AGENT_SECRET and VOQALIZE_CORTEX_URL in .env. With PARSER_MODE=auto every sentence that is
more than "haan" or "cancel" uses one free-tier LLM request, unless the same sentence is in the cache.
"""
import asyncio
import logging
import os
import signal
import sys
from pathlib import Path

from voqalize.sdk import configure_logging, serve
from voqalize.sdk.wire.transport import PermanentClose

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from agent.engine import StoreEngine  # noqa: E402
from common import db  # noqa: E402,F401  (loads .env)
from scripts.budget import print_budget  # noqa: E402
from voice.brain import DEFAULT_HEARING, brain_factory  # noqa: E402

NEEDED = ("VOQALIZE_AGENT_ID", "VOQALIZE_AGENT_SECRET", "VOQALIZE_CORTEX_URL")


async def main() -> None:
    task = asyncio.current_task()
    for sig in (signal.SIGINT, signal.SIGTERM):  # close the engine properly, so a confirm in progress finishes
        asyncio.get_running_loop().add_signal_handler(sig, task.cancel)
    async with StoreEngine() as engine:
        print(f"Engine ready, {len(engine.products)} products. Connecting agent {os.environ['VOQALIZE_AGENT_ID']}...", flush=True)
        await serve(brain_factory(engine), version="1.0.0", cortex_url=os.environ["VOQALIZE_CORTEX_URL"],
                    api_key=os.environ["VOQALIZE_AGENT_SECRET"])


if __name__ == "__main__":
    if missing := [name for name in NEEDED if not os.getenv(name)]:
        sys.exit(f"Missing in .env: {', '.join(missing)}")
    configure_logging()
    logging.basicConfig(level=logging.WARNING)
    print(f"PARSER_MODE={os.getenv('PARSER_MODE') or 'auto'}")
    print(f"STT_MODEL={os.getenv('STT_MODEL') or DEFAULT_HEARING}")
    print_budget()
    try:
        asyncio.run(main())
    except asyncio.CancelledError:
        print("Stopped.")
    except PermanentClose as e:
        sys.exit(f"Voqalize refused the connection: {e}")
