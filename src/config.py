"""
تنظیمات ShayanChat با Pydantic.

پلتفرم پیش‌فرض «بله» است: API بازوهای بله با API بات تلگرام سازگار است و
تفاوت فقط در آدرس پایه (base_url) و توکن است؛ به همین دلیل با
``BOT_PLATFORM=telegram`` همین کد بدون تغییر روی تلگرام هم اجرا می‌شود.
"""

from __future__ import annotations

from pydantic import Field, field_validator

try:
    from pydantic_settings import BaseSettings, SettingsConfigDict
except ImportError:  # pragma: no cover - در محیط تست بدون کتابخانه
    from pydantic import BaseModel as BaseSettings  # type: ignore

    SettingsConfigDict = dict  # type: ignore


class Settings(BaseSettings):
    """تنظیمات کلی برنامه (از متغیرهای محیطی / فایل .env خوانده می‌شود)."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        populate_by_name=True,
        protected_namespaces=(),
    )

    # --- پلتفرم پیام‌رسان: «bale» (پیش‌فرض) یا «telegram» ---
    bot_platform: str = Field(default="bale", alias="BOT_PLATFORM")
    # توکن عمومی (اختیاری)؛ اگر تنظیم شود روی هر دو پلتفرم استفاده می‌شود
    bot_token_generic: str = Field(default="", alias="BOT_TOKEN")
    bale_bot_token: str = Field(default="", alias="BALE_BOT_TOKEN")
    telegram_bot_token: str = Field(default="", alias="TELEGRAM_BOT_TOKEN")
    # آدرس پایهٔ API؛ کتابخانهٔ python-telegram-bot توکن را مستقیم می‌چسباند،
    # پس مقدار پیش‌فرض باید «.../bot» باشد نه «.../bot<token>».
    bale_api_base_url: str = Field(
        default="https://tapi.bale.ai/bot", alias="BALE_API_BASE_URL"
    )
    bale_api_base_file_url: str = Field(
        default="https://tapi.bale.ai/file/bot", alias="BALE_API_BASE_FILE_URL"
    )
    telegram_api_base_url: str = Field(
        default="https://api.telegram.org/bot", alias="TELEGRAM_API_BASE_URL"
    )
    telegram_api_base_file_url: str = Field(
        default="https://api.telegram.org/file/bot", alias="TELEGRAM_API_BASE_FILE_URL"
    )

    # --- موتور مدل: Ollama محلی یا API ابری سازگار با OpenAI ---
    ollama_host: str = Field(default="http://127.0.0.1:11434", alias="OLLAMA_HOST")
    model_name: str = Field(
        default="hf.co/igorls/gemma-4-12B-it-heretic-GGUF:Q4_K_M", alias="MODEL_NAME"
    )
    temperature: float = Field(default=0.3, ge=0.0, le=2.0, alias="TEMPERATURE")
    top_p: float = Field(default=0.9, ge=0.0, le=1.0, alias="TOP_P")
    max_tokens: int = Field(default=2048, ge=64, le=32768, alias="MAX_TOKENS")
    num_ctx: int = Field(default=8192, ge=512, le=65536, alias="NUM_CTX")
    llm_timeout: int = Field(default=0, ge=0, le=3600, alias="LLM_TIMEOUT")
    ollama_keep_alive: str = Field(default="2h", alias="OLLAMA_KEEP_ALIVE")
    # نگهبان جریان پاسخ (همان منطق IRCbot): مهلت نخستین تکه / سکوت پس از آن / سقف کل
    stream_first_token_timeout: int = Field(
        default=300, ge=0, le=7200, alias="STREAM_FIRST_TOKEN_TIMEOUT"
    )
    stream_stall_timeout: int = Field(default=0, ge=0, le=1800, alias="STREAM_STALL_TIMEOUT")
    stream_total_timeout: int = Field(default=0, ge=0, le=7200, alias="STREAM_TOTAL_TIMEOUT")
    stream_max_continuations: int = Field(
        default=3, ge=0, le=10, alias="STREAM_MAX_CONTINUATIONS"
    )
    # API ابری اختیاری (Groq/OpenRouter و...)؛ با API_KEY فعال می‌شود و در خطا
    # به Ollama محلی برمی‌گردد.
    api_key: str = Field(default="", alias="API_KEY")
    api_base_url: str = Field(
        default="https://api.groq.com/openai/v1", alias="API_BASE_URL"
    )
    api_model: str = Field(default="llama-3.3-70b-versatile", alias="API_MODEL")
    # مدل بینایی برای تحلیل عکس؛ خالی = مدل فعال
    vision_model: str = Field(default="", alias="VISION_MODEL")
    show_thinking: bool = Field(default=False, alias="SHOW_THINKING")
    show_speed_stats: bool = Field(default=False, alias="SHOW_SPEED_STATS")

    # --- حافظه گفتگو ---
    max_history_turns: int = Field(default=15, ge=1, le=100, alias="MAX_HISTORY_TURNS")
    max_saved_sessions: int = Field(default=5000, ge=0, alias="MAX_SAVED_SESSIONS")
    max_file_chars: int = Field(default=6000, ge=500, le=40000, alias="MAX_FILE_CHARS")

    # --- شخصیت و دسترسی ---
    default_persona: str = Field(default="general", alias="DEFAULT_PERSONA")
    allowed_user_ids: str = Field(default="", alias="ALLOWED_USER_IDS")
    allowed_chat_ids: str = Field(default="", alias="ALLOWED_CHAT_IDS")
    owner_user_ids: str = Field(default="", alias="OWNER_USER_IDS")

    state_dir: str = Field(default=".state", alias="STATE_DIR")
    log_level: str = Field(default="INFO", alias="LOG_LEVEL")
    # پیام‌هایی کهنه‌تر از این تعداد ثانیه باشند بی‌پاسخ رد می‌شوند (۰ = خاموش).
    # بله و تلگرام هر دو آپدیت‌ها را تا ۲۴ ساعت نگه می‌دارند.
    max_update_age_seconds: int = Field(
        default=86400, ge=0, le=86400, alias="MAX_UPDATE_AGE_SECONDS"
    )
    # مدت اجرای ربات به دقیقه؛ پس از آن ربات خودش را graceful متوقف می‌کند
    # (۰ = بدون محدودیت). برای GitHub Actions که سقف جاب ۳۶۰ دقیقه است
    # مثلاً 330 بگذارید تا هر ران قبل از کشته‌شدن، تمیز تمام شود.
    run_duration_minutes: float = Field(default=0.0, ge=0.0, alias="RUN_DURATION_MINUTES")

    @field_validator("ollama_host", "bale_api_base_url", "bale_api_base_file_url",
                     "telegram_api_base_url", "telegram_api_base_file_url")
    @classmethod
    def strip_trailing_slash(cls, v: str) -> str:
        return v.rstrip("/")

    @field_validator("bot_platform")
    @classmethod
    def normalize_platform(cls, v: str) -> str:
        platform = (v or "bale").strip().lower()
        if platform not in {"bale", "telegram"}:
            raise ValueError("BOT_PLATFORM باید «bale» یا «telegram» باشد")
        return platform

    # --- دسترسی مشتق‌شده بر اساس پلتفرم فعال ---

    @property
    def platform(self) -> str:
        return self.bot_platform

    @property
    def platform_label(self) -> str:
        return "بله" if self.platform == "bale" else "تلگرام"

    @property
    def token_env_name(self) -> str:
        return "BALE_BOT_TOKEN" if self.platform == "bale" else "TELEGRAM_BOT_TOKEN"

    @property
    def bot_token(self) -> str:
        """توکن پلتفرم فعال؛ فاصله‌های اطراف حذف و BOT_TOKEN عمومی مقدم است."""
        if self.bot_token_generic:
            return self.bot_token_generic.strip()
        token = self.bale_bot_token if self.platform == "bale" else self.telegram_bot_token
        return token.strip()

    @property
    def bot_base_url(self) -> str:
        if self.platform == "bale":
            return self.bale_api_base_url.rstrip("/")
        return self.telegram_api_base_url.rstrip("/")

    @property
    def bot_base_file_url(self) -> str:
        if self.platform == "bale":
            return self.bale_api_base_file_url.rstrip("/")
        return self.telegram_api_base_file_url.rstrip("/")


def get_settings() -> Settings:
    """دریافت تنظیمات معتبرشده."""
    return Settings()
