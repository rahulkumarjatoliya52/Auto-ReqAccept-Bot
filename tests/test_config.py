import pytest

from reqbot.config import DEFAULT_WELCOME_TEXT, Config, ConfigError, parse_buttons

REQUIRED = {
    "API_ID": "12345",
    "API_HASH": "abcdef",
    "BOT_TOKEN": "1:token",
    "ADMINS": "111",
    "DB_URL": "mongodb://localhost:27017",
}
OPTIONAL = [
    "DB_NAME", "AUTO_APPROVE", "APPROVE_DELAY", "ALLOWED_CHATS", "SEND_WELCOME",
    "WELCOME_TEXT", "WELCOME_MSG", "default_text", "WELCOME_PHOTO", "WELCOME_BUTTONS",
    "START_TEXT", "START_PHOTO", "START_BUTTONS", "LOG_CHANNEL", "BROADCAST_DELAY",
    "WEB_SERVER", "PORT", "LOG_LEVEL",
]


@pytest.fixture
def env(monkeypatch):
    for name in OPTIONAL:
        monkeypatch.delenv(name, raising=False)
    for name, value in REQUIRED.items():
        monkeypatch.setenv(name, value)
    return monkeypatch


def test_defaults_when_only_required_vars_are_set(env):
    cfg = Config.from_env()
    assert cfg.api_id == 12345
    assert cfg.admins == (111,)
    assert cfg.db_name == "Cluster0"
    assert cfg.auto_approve is True
    assert cfg.approve_delay == 0
    assert cfg.allowed_chats == ()
    assert cfg.welcome_text == DEFAULT_WELCOME_TEXT
    assert cfg.start_buttons == ()
    assert cfg.log_channel is None
    assert cfg.port == 8000


@pytest.mark.parametrize("missing", sorted(REQUIRED))
def test_missing_required_var_is_reported_by_name(env, missing):
    env.delenv(missing)
    with pytest.raises(ConfigError, match=missing):
        Config.from_env()


def test_admins_and_chats_accept_spaces_and_commas(env):
    env.setenv("ADMINS", "111, 222  333")
    env.setenv("ALLOWED_CHATS", "-1001234567890,-1009876543210")
    cfg = Config.from_env()
    assert cfg.admins == (111, 222, 333)
    assert cfg.allowed_chats == (-1001234567890, -1009876543210)


def test_non_numeric_admin_is_rejected(env):
    env.setenv("ADMINS", "111 @someone")
    with pytest.raises(ConfigError, match="ADMINS"):
        Config.from_env()


@pytest.mark.parametrize("raw, expected", [("true", True), ("ON", True), ("0", False), ("no", False)])
def test_booleans(env, raw, expected):
    env.setenv("AUTO_APPROVE", raw)
    assert Config.from_env().auto_approve is expected


def test_bad_boolean_is_rejected(env):
    env.setenv("SEND_WELCOME", "maybe")
    with pytest.raises(ConfigError, match="SEND_WELCOME"):
        Config.from_env()


def test_negative_delay_is_rejected(env):
    env.setenv("APPROVE_DELAY", "-5")
    with pytest.raises(ConfigError, match="APPROVE_DELAY"):
        Config.from_env()


def test_typed_newlines_become_line_breaks(env):
    env.setenv("WELCOME_TEXT", r"Hi {mention}\n\nWelcome")
    assert Config.from_env().welcome_text == "Hi {mention}\n\nWelcome"


def test_v1_welcome_variable_is_still_read(env):
    env.setenv("WELCOME_MSG", "Old style welcome")
    assert Config.from_env().welcome_text == "Old style welcome"


def test_welcome_text_wins_over_v1_name(env):
    env.setenv("WELCOME_MSG", "old")
    env.setenv("WELCOME_TEXT", "new")
    assert Config.from_env().welcome_text == "new"


def test_buttons_rows_and_columns():
    rows = parse_buttons(r"📢 Updates - https://t.me/a | 💬 Support - https://t.me/b\nSite - tg://resolve?domain=x")
    assert rows == (
        (("📢 Updates", "https://t.me/a"), ("💬 Support", "https://t.me/b")),
        (("Site", "tg://resolve?domain=x"),),
    )


def test_button_text_may_contain_a_dash():
    assert parse_buttons("Movies - New - https://t.me/a") == ((("Movies - New", "https://t.me/a"),),)


@pytest.mark.parametrize("raw", ["Just text", "Text - not-a-url", " - https://t.me/a"])
def test_bad_buttons_are_rejected(raw):
    with pytest.raises(ConfigError):
        parse_buttons(raw, "START_BUTTONS")


def test_empty_buttons():
    assert parse_buttons("") == ()
