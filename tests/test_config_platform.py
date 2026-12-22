"""تست تنظیمات پلتفرم بله/تلگرام."""

import pytest
from pydantic import ValidationError

from src.config import Settings


def make_settings(**overrides) -> Settings:
    base = {"BOT_PLATFORM": "bale", "BALE_BOT_TOKEN": "bale-token", "TELEGRAM_BOT_TOKEN": "tg-token"}
    base.update(overrides)
    return Settings(**base)


def test_bale_is_platform_from_settings():
    settings = make_settings(BOT_PLATFORM="BALE")
    assert settings.platform == "bale"
    assert settings.platform_label == "بله"
    assert settings.bot_token == "bale-token"
    assert settings.token_env_name == "BALE_BOT_TOKEN"
    # کتابخانه توکن را مستقیم می‌چسباند: آدرس باید به «/bot» ختم شود، نه «/bot<token>»
    assert settings.bot_base_url == "https://tapi.bale.ai/bot"
    assert settings.bot_base_file_url == "https://tapi.bale.ai/file/bot"


def test_telegram_platform():
    settings = make_settings(BOT_PLATFORM="telegram")
    assert settings.platform == "telegram"
    assert settings.bot_token == "tg-token"
    assert settings.token_env_name == "TELEGRAM_BOT_TOKEN"
    assert settings.bot_base_url == "https://api.telegram.org/bot"
    assert settings.bot_base_file_url == "https://api.telegram.org/file/bot"


def test_generic_token_takes_precedence():
    settings = make_settings(BOT_TOKEN="generic-token")
    assert settings.bot_token == "generic-token"


def test_bot_token_strips_surrounding_whitespace():
    bale = make_settings(BALE_BOT_TOKEN=" \n bale-token\t ")
    assert bale.bot_token == "bale-token"

    telegram = make_settings(
        BOT_PLATFORM="telegram", TELEGRAM_BOT_TOKEN="\r\ntg-token\n"
    )
    assert telegram.bot_token == "tg-token"

    generic = make_settings(BOT_TOKEN="\n generic-token \n")
    assert generic.bot_token == "generic-token"


def test_unknown_platform_rejected():
    with pytest.raises(ValidationError):
        make_settings(BOT_PLATFORM="whatsapp")


def test_trailing_slashes_stripped():
    settings = make_settings(
        BALE_API_BASE_URL="https://tapi.bale.ai/bot/",
        OLLAMA_HOST="http://127.0.0.1:11434/",
    )
    assert settings.bot_base_url == "https://tapi.bale.ai/bot"
    assert settings.ollama_host == "http://127.0.0.1:11434"


def test_serious_defaults():
    settings = make_settings()
    assert settings.default_persona == "general"
    assert settings.model_name == "gemma4:12b"
    assert settings.num_ctx == 4096
    assert settings.temperature == 0.3
    assert settings.show_thinking is False


def test_run_duration_default_and_parse():
    assert make_settings().run_duration_minutes == 0.0
    assert make_settings(RUN_DURATION_MINUTES="330").run_duration_minutes == 330.0
    assert make_settings(RUN_DURATION_MINUTES="0.5").run_duration_minutes == 0.5
