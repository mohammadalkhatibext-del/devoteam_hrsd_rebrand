"""Docker entrypoint for the trainer worker container.

Run with:
  python -m my_agents.trainer.main
"""

import asyncio
import logging
import sys
from pathlib import Path

_backend_dir = Path(__file__).resolve().parent.parent.parent
if str(_backend_dir) not in sys.path:
    sys.path.insert(0, str(_backend_dir))

from dotenv import load_dotenv
load_dotenv(dotenv_path=_backend_dir.parent / ".env", override=True)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s — %(message)s",
)

import db.pool as _pool_module
from db.pool import init_pool, close_pool
from my_agents.trainer.worker import run_trainer

_POLL_INTERVAL_S = 60

logger = logging.getLogger("trainer.main")


async def main() -> None:
    await init_pool()
    logger.info("Trainer worker started — polling every %ds", _POLL_INTERVAL_S)
    try:
        while True:
            try:
                await run_trainer()
            except Exception as exc:
                logger.error("Trainer run failed: %s", exc)
            await asyncio.sleep(_POLL_INTERVAL_S)
    finally:
        await close_pool()


if __name__ == "__main__":
    asyncio.run(main())
