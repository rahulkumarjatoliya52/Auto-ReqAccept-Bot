"""Settings, read from environment variables (or a local ``.env`` file).

Nothing user-facing is hard-coded elsewhere: texts, photos, buttons, admins and
behaviour switches all come from here. See ``.env.example`` for every variable.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass

from dotenv import load_dotenv

# Load a local .env file if there is one. Variables already set in the real
# environment (Koyeb, Heroku, Docker…) always win over the file.
load_dotenv(override=False)

# A keyboard is a list of rows; a row is a list of (text, url) buttons.
Keyboard = tuple[tuple[tuple[str, str], ...], ...]

DEFAULT_START_TEXT = (
    "👋 <b>Hello {mention}!</b>\n\n"
    "Welcome to <b>{bot_name}</b>. Requests to join our channels are approved "
    "automatically, so just tap a join link and you're in."
)

DEFAULT_WELCOME_TEXT = "👋 <b>Hi {mention}!</b>\n\nWelcome to <b>{title}</b> 🎉"

_TRUE = {"1", "true", "yes", "y", "on"}
_FALSE = {"0", "false", "no", "n", "off"}
_BUTTON_URL = re.compile(r"^(https?|tg)://\S+$", re.IGNORECASE)
_HTTP_URL = re.compile(r"^https?://\S+$", re.IGNORECASE)


class ConfigError(RuntimeError):
    """A required setting is missing or a value is malformed."""


def _raw(name: str) -> str:
    return (os.environ.get(name) or "").strip()


def _required(name: str) -> str:
    value = _raw(name)
    if not value:
        raise ConfigError(f"{name} is required but not set.")
    return value


def _int(name: str, default: int | None = None, *, required: bool = False) -> int | None:
    raw = _required(name) if required else _raw(name)
    if not raw:
        return default
    try:
        return int(raw)
    except ValueError:
        raise ConfigError(f"{name} must be a whole number, got {raw!r}.") from None


def _float(name: str, default: float) -> float:
    raw = _raw(name)
    if not raw:
        return default
    try:
        return float(raw)
    except ValueError:
        raise ConfigError(f"{name} must be a number, got {raw!r}.") from None


def _bool(name: str, default: bool) -> bool:
    raw = _raw(name).lower()
    if not raw:
        return default
    if raw in _TRUE:
        return True
    if raw in _FALSE:
        return False
    raise ConfigError(f"{name} must be true or false, got {raw!r}.")


def _id_list(name: str, *, required: bool = False) -> tuple[int, ...]:
    raw = _required(name) if required else _raw(name)
    try:
        return tuple(int(part) for part in re.split(r"[\s,]+", raw) if part)
    except ValueError:
        raise ConfigError(
            f"{name} must be numeric Telegram IDs separated by spaces or commas, got {raw!r}."
        ) from None


def _text(*names: str, default: str = "") -> str:
    """First non-empty variable among ``names``; a typed ``\\n`` becomes a line break."""
    for name in names:
        raw = _raw(name)
        if raw:
            return raw.replace("\\n", "\n")
    return default


def _ping_url(web_server: bool) -> str | None:
    """The keep-alive URL: PING_URL, or the public address the host gives the service."""
    url = _raw("PING_URL")
    if not url and web_server:
        if domain := _raw("KOYEB_PUBLIC_DOMAIN"):  # Koyeb: hostname only
            url = f"https://{domain}/health"
        elif external := _raw("RENDER_EXTERNAL_URL"):  # Render: full URL
            url = external.rstrip("/") + "/health"
    if url and not _HTTP_URL.match(url):
        raise ConfigError(f"PING_URL must start with http:// or https://, got {url!r}.")
    return url or None


def parse_buttons(raw: str, name: str = "buttons") -> Keyboard:
    """Parse ``Text - URL | Text - URL`` rows, one row per line.

    ``\\n`` (typed or real) starts a new row, ``|`` separates buttons in a row,
    and the last `` - `` in each button separates its text from its URL.
    """
    rows = []
    for line in raw.replace("\\n", "\n").splitlines():
        row = []
        for chunk in line.split("|"):
            chunk = chunk.strip()
            if not chunk:
                continue
            text, sep, url = chunk.rpartition(" - ")
            text, url = text.strip(), url.strip()
            if not sep or not text or not _BUTTON_URL.match(url):
                raise ConfigError(
                    f"{name}: can't read button {chunk!r}. "
                    "Use 'Text - https://link', separate buttons with '|' and rows with '\\n'."
                )
            row.append((text, url))
        if row:
            rows.append(tuple(row))
    return tuple(rows)


@dataclass(frozen=True, slots=True)
class Config:
    # Telegram
    api_id: int
    api_hash: str
    bot_token: str
    admins: tuple[int, ...]
    # Storage: MongoDB, a users.json backup in the log channel, or both
    db_url: str | None
    db_name: str
    backup_interval: int
    # Join requests
    auto_approve: bool
    approve_delay: int
    allowed_chats: tuple[int, ...]
    send_welcome: bool
    welcome_text: str
    welcome_photo: str
    welcome_buttons: Keyboard
    # /start
    start_text: str
    start_photo: str
    start_buttons: Keyboard
    # Extras
    log_channel: int | None
    broadcast_rate: float
    web_server: bool
    port: int
    log_level: str
    # Keep-alive (None = off)
    ping_url: str | None
    ping_interval: int

    @classmethod
    def from_env(cls) -> Config:
        approve_delay = _int("APPROVE_DELAY", 0)
        broadcast_rate = _float("BROADCAST_RATE", 25)
        port = _int("PORT", 8000)
        log_level = (_raw("LOG_LEVEL") or "INFO").upper()
        web_server = _bool("WEB_SERVER", True)
        ping_interval = _int("PING_INTERVAL", 300)
        backup_interval = _int("BACKUP_INTERVAL", 600)
        db_url = _raw("DB_URL") or None
        log_channel = _int("LOG_CHANNEL")

        if approve_delay < 0:
            raise ConfigError("APPROVE_DELAY can't be negative.")
        if not 1 <= broadcast_rate <= 30:
            # Telegram allows bots about 30 messages a second to different users.
            raise ConfigError("BROADCAST_RATE must be between 1 and 30 messages a second.")
        if not 1 <= port <= 65535:
            raise ConfigError(f"PORT must be between 1 and 65535, got {port}.")
        if log_level not in {"DEBUG", "INFO", "WARNING", "ERROR"}:
            raise ConfigError("LOG_LEVEL must be DEBUG, INFO, WARNING or ERROR.")
        if ping_interval < 0:
            raise ConfigError("PING_INTERVAL can't be negative (0 turns the keep-alive off).")
        if backup_interval < 60:
            raise ConfigError("BACKUP_INTERVAL must be at least 60 seconds.")
        if not db_url and not log_channel:
            raise ConfigError(
                "Set DB_URL or LOG_CHANNEL (or both): the bot needs somewhere to save its users."
            )

        return cls(
            api_id=_int("API_ID", required=True),
            api_hash=_required("API_HASH"),
            bot_token=_required("BOT_TOKEN"),
            admins=_id_list("ADMINS", required=True),
            db_url=db_url,
            db_name=_raw("DB_NAME") or "Cluster0",
            backup_interval=backup_interval,
            auto_approve=_bool("AUTO_APPROVE", True),
            approve_delay=approve_delay,
            allowed_chats=_id_list("ALLOWED_CHATS"),
            send_welcome=_bool("SEND_WELCOME", True),
            # WELCOME_MSG and default_text are older names, still accepted.
            welcome_text=_text(
                "WELCOME_TEXT", "WELCOME_MSG", "default_text", default=DEFAULT_WELCOME_TEXT
            ),
            welcome_photo=_raw("WELCOME_PHOTO"),
            welcome_buttons=parse_buttons(_raw("WELCOME_BUTTONS"), "WELCOME_BUTTONS"),
            start_text=_text("START_TEXT", default=DEFAULT_START_TEXT),
            start_photo=_raw("START_PHOTO"),
            start_buttons=parse_buttons(_raw("START_BUTTONS"), "START_BUTTONS"),
            log_channel=log_channel,
            broadcast_rate=broadcast_rate,
            web_server=web_server,
            port=port,
            log_level=log_level,
            ping_url=_ping_url(web_server) if ping_interval else None,
            ping_interval=ping_interval,
        )
