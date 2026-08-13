"""Docker entrypoint for the chunker container.

Run with:
  python -m chunker.main
"""

import asyncio
import logging
import sys
from pathlib import Path

# Ensure backend/ is on sys.path (mirrors backend/main.py bootstrap)
_backend_dir = Path(__file__).resolve().parent.parent
if str(_backend_dir) not in sys.path:
    sys.path.insert(0, str(_backend_dir))

from dotenv import load_dotenv
load_dotenv(dotenv_path=_backend_dir.parent / ".env", override=True)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s — %(message)s",
)

from db.pool import init_pool, close_pool
from chunker.worker import run_worker


async def main() -> None:
    await init_pool()
    try:
        await run_worker()
    finally:
        await close_pool()


if __name__ == "__main__":
    asyncio.run(main())
