"""Entry point: ``python bot.py``."""

import asyncio
import logging
import sys

from reqbot.config import Config, ConfigError


def main() -> None:
    try:
        cfg = Config.from_env()
    except ConfigError as exc:
        sys.exit(f"Configuration error: {exc}\nSee .env.example for every setting.")

    logging.basicConfig(
        level=cfg.log_level,
        format="%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )
    logging.getLogger("pyrogram").setLevel(logging.WARNING)
    log = logging.getLogger("reqbot")

    from pymongo.errors import PyMongoError
    from pyrogram.errors import RPCError

    from reqbot.core import run

    try:
        exit_code = asyncio.run(run(cfg))
    except KeyboardInterrupt:
        exit_code = 0
        pass
    except PyMongoError as exc:
        log.critical("Can't use MongoDB. Check DB_URL and the database's network access.\n%s", exc)
        sys.exit(1)
    except RPCError as exc:
        log.critical("Telegram refused to start the bot. Check API_ID, API_HASH and BOT_TOKEN.\n%s", exc)
        sys.exit(1)
    sys.exit(exit_code)  # 1 asks the host to restart the bot


if __name__ == "__main__":
    main()
