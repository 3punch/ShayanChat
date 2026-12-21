"""
نقطهٔ ورود ShayanChat — دستیار جدی برای بله (پیش‌فرض) و تلگرام.

اجرا:
    python bot.py

با BOT_PLATFORM=telegram در .env همین کد روی تلگرام اجرا می‌شود.
"""

import sys

from telegram.error import InvalidToken

from src.chat_bot import ShayanChatBot
from src.config import get_settings
from src.logging_config import setup_logging
from src.memory import MemoryManager


def main() -> None:
    settings = get_settings()
    logger = setup_logging(settings.log_level)

    logger.info("=" * 60)
    logger.info("راه‌اندازی ShayanChat روی پلتفرم «%s»...", settings.platform_label)
    logger.info("آدرس موتور مدل: %s", settings.ollama_host)
    logger.info("مدل پیش‌فرض: %s", settings.model_name)
    if settings.api_key:
        logger.info("API ابری فعال است: %s", settings.api_model)
    logger.info("شخصیت پیش‌فرض: %s", settings.default_persona)
    if settings.run_duration_minutes > 0:
        logger.info("مدت اجرای محدود: %.1f دقیقه (توقف خودکار)", settings.run_duration_minutes)
    logger.info("=" * 60)

    if not settings.bot_token:
        logger.error(
            "توکن ربات تنظیم نشده است!\n"
            "در فایل .env مقدار %s را قرار دهید (برای بله از @botfather در ble.ir/botfather).\n"
            "برای نمونه به .env.example مراجعه فرمایید.",
            settings.token_env_name,
        )
        sys.exit(1)

    memory = MemoryManager(
        state_dir=settings.state_dir,
        max_turns=settings.max_history_turns,
        max_saved_sessions=settings.max_saved_sessions,
        default_persona=settings.default_persona,
    )
    bot_service = ShayanChatBot(settings=settings, memory=memory)
    app = bot_service.build_application()

    logger.info("ربات فعال شد و در حال دریافت پیام‌ها از %s است...", settings.platform_label)
    try:
        # drop_pending_updates=False: پیام‌های زمان خاموشی در صف پلتفرم
        # می‌مانند و در اجرای بعدی پاسخ داده می‌شوند (نگهبان سن پیام
        # MAX_UPDATE_AGE_SECONDS از پاسخ به پیام خیلی کهنه جلوگیری می‌کند).
        app.run_polling(drop_pending_updates=False)
    except InvalidToken:
        logger.error(
            "توکن %s نامعتبر یا لغو شده است! آن را از BotFather پلتفرم بگیرید و در .env بگذارید.",
            settings.token_env_name,
        )
        sys.exit(1)
    except KeyboardInterrupt:
        logger.info("توقف ربات توسط کاربر درخواست شد.")


if __name__ == "__main__":
    main()
