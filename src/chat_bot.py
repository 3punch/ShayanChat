"""
ربات گفت‌وگوی ShayanChat برای پیام‌رسان بله (پیش‌فرض) و تلگرام.

همان جریان کاری نسخهٔ تلگرامی IRCbot: پاسخ جریانی مدل (Ollama محلی یا
API ابری سازگار با OpenAI) با ویرایش تدریجی پیش‌نمایش، حافظهٔ ماندگار هر
چت، شخصیت‌های قابل انتخاب و کنترل دسترسی. تفاوت‌ها نسبت به نسخهٔ طنز:

- شخصیت‌ها فقط حرفه‌ای‌اند (general/coder/academic/concise) و قواعد جدی
  همیشه به پرامپت سیستمی چسبانده می‌شود؛ /joke و مودها حذف شده‌اند.
- پلتفرم از تنظیمات می‌آید: روی بله با base_url‏‎ tapi.bale.ai‎ و روی
  تلگرام با base_url پیش‌فرض کتابخانه اجرا می‌شود (هر دو با long polling).
- برای سازگاری با بله از parse_mode، ری‌اکشن و APIهای اختصاصی تلگرام
  استفاده نمی‌شود؛ فقط متن ساده، صفحه‌کلید شیشه‌ای و ویرایش پیام.
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import io
import json
import logging
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from telegram import Bot, InlineKeyboardButton, InlineKeyboardMarkup, InputFile, Update
from telegram.constants import ChatAction
from telegram.error import NetworkError, RetryAfter, TimedOut
from telegram.ext import (
    Application,
    ApplicationBuilder,
    ApplicationHandlerStop,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    TypeHandler,
    filters,
)

from src.access import AccessPolicy
from src.config import Settings
from src.formatter import (
    MAX_CHUNK_SIZE,
    format_response_with_thinking,
    split_message,
    tidy_markdown,
)
from src.llm import (
    LLMError,
    OllamaConnectionError,
    OllamaModelNotFoundError,
    OllamaTimeoutError,
    extract_thinking,
    get_available_models,
    stream_generate,
    strip_thinking_partial,
)
from src.memory import MemoryManager
from src.personas import PERSONAS, get_persona, list_personas

log = logging.getLogger("bot.chat")

# فاصلهٔ ویرایش پیش‌نمایش جریانی (ثانیه)؛ کمتر از این، API بله/تلگرام را اذیت می‌کند
STREAM_EDIT_INTERVAL = 1.2

TEXT_FILE_SUFFIXES = {
    ".txt", ".md", ".log", ".json", ".csv", ".html", ".xml", ".yml", ".yaml",
    ".py", ".js", ".ts", ".java", ".c", ".cpp", ".go", ".rs", ".sh", ".sql",
}
MAX_DOCUMENT_BYTES = 2_000_000

STREAM_PLACEHOLDER = "در حال تولید پاسخ…"
ACCESS_DENIED = "دسترسی شما به این ربات مجاز نیست."


class ShayanChatBot:
    """سرویس ربات: هندلرهای دستورات و پیام‌ها + جریان پاسخ مدل."""

    def __init__(self, settings: Settings, memory: MemoryManager):
        self.settings = settings
        self.memory = memory
        self.access = AccessPolicy.from_settings(settings)
        self.app: Application | None = None
        self._locks: dict[int, asyncio.Lock] = {}
        self._locks_guard = asyncio.Lock()
        self._bot_username: str | None = None
        self._bot_id: int | None = None
        self._auto_stop_task: asyncio.Task | None = None

    # ---------------------------------------------------------------- ساخت اپ

    def build_application(self) -> Application:
        """ساخت Application روی پلتفرم تنظیم‌شده (بله به‌صورت پیش‌فرض)."""
        bot = Bot(
            token=self.settings.bot_token,
            base_url=self.settings.bot_base_url,
            base_file_url=self.settings.bot_base_file_url,
        )
        app = (
            ApplicationBuilder()
            .bot(bot)
            .post_init(self._post_init)
            .build()
        )

        # نگهبان پیش از همهٔ هندلرها: رد پیام کهنه + کنترل دسترسی
        app.add_handler(TypeHandler(Update, self._precheck), group=-1)

        app.add_handler(CommandHandler("start", self.cmd_start))
        app.add_handler(CommandHandler("help", self.cmd_help))
        app.add_handler(CommandHandler(["new", "clear", "reset"], self.cmd_reset))
        app.add_handler(CommandHandler("persona", self.cmd_persona))
        app.add_handler(CommandHandler("model", self.cmd_model))
        app.add_handler(CommandHandler(["history", "stats"], self.cmd_history))
        app.add_handler(CommandHandler("export", self.cmd_export))
        app.add_handler(CommandHandler("undo", self.cmd_undo))
        app.add_handler(CommandHandler("id", self.cmd_id))
        app.add_handler(CommandHandler("remember", self.cmd_remember))
        app.add_handler(CommandHandler("memories", self.cmd_memories))
        app.add_handler(CommandHandler("forget", self.cmd_forget))

        app.add_handler(CallbackQueryHandler(self.handle_callback))
        app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, self.handle_text_message))
        app.add_handler(MessageHandler(filters.PHOTO, self.handle_photo))
        app.add_handler(MessageHandler(filters.Document.ALL, self.handle_document))
        app.add_error_handler(self.handle_error)

        self.app = app
        return app

    async def _post_init(self, app: Application) -> None:
        try:
            me = await app.bot.get_me()
            self._bot_username = me.username
            self._bot_id = me.id
            log.info(
                "ربات روی پلتفرم «%s» فعال شد: @%s (id=%s)",
                self.settings.platform_label,
                me.username,
                me.id,
            )
        except Exception as exc:  # راه‌اندازی به getMe وابسته نیست
            log.warning("دریافت مشخصات ربات ناموفق بود و ادامه داده می‌شود: %s", exc)
        with contextlib.suppress(Exception):
            await app.bot.set_my_commands(
                [
                    ("start", "شروع و معرفی ربات"),
                    ("help", "راهنمای دستورات"),
                    ("new", "آغاز گفت‌وگوی جدید"),
                    ("persona", "انتخاب شخصیت"),
                    ("history", "وضعیت و تاریخچه گفتگو"),
                    ("remember", "ذخیره یک نکته ماندگار"),
                    ("memories", "نمایش نکات ذخیره‌شده"),
                    ("forget", "حذف نکته ذخیره‌شده"),
                    ("undo", "واگرد آخرین نوبت گفتگو"),
                    ("id", "نمایش شناسه کاربر و چت"),
                ]
            )
        minutes = float(self.settings.run_duration_minutes or 0)
        if minutes > 0:
            log.info("توقف خودکار پس از %.1f دقیقه تنظیم شد (حالت اجرای محدود).", minutes)
            self._auto_stop_task = asyncio.get_running_loop().create_task(
                self._auto_stop(app, minutes * 60)
            )

    async def _auto_stop(self, app: Application, delay_seconds: float) -> None:
        """پس از مهلت مقرر، Application را graceful متوقف می‌کند.

        برای محیط‌هایی مثل GitHub Actions که هر جاب سقف زمانی دارد؛ توقف از
        داخل باعث می‌شود polling تمیز بسته شود (نه کشته‌شدن وسط ذخیرهٔ حافظه).
        """
        try:
            await asyncio.sleep(delay_seconds)
        except asyncio.CancelledError:
            return
        log.info("مهلت اجرای تعیین‌شده رسید؛ ربات در حال توقف است…")
        with contextlib.suppress(Exception):
            # Application.stop() alone leaves Updater polling; stop_running()
            # exits run_polling(), which then stops the updater and shuts down cleanly.
            app.stop_running()

    # ---------------------------------------------------------------- نگهبان‌ها

    async def _precheck(
        self, update: Update, context: ContextTypes.DEFAULT_TYPE
    ) -> None:
        """پیش از همهٔ هندلرها: پیام کهنه و کاربر غیرمجاز متوقف می‌شود.

        دستور /id همیشه مجاز است تا کاربر تازه بتواند شناسه‌اش را برای
        allowlist پیدا کند.
        """
        message = update.effective_message
        if message is not None and self.settings.max_update_age_seconds > 0:
            date = getattr(message, "date", None)
            if date is not None:
                age = datetime.now(UTC).timestamp() - date.timestamp()
                if age > self.settings.max_update_age_seconds:
                    raise ApplicationHandlerStop

        text = (getattr(message, "text", None) or "") if message is not None else ""
        first_token = text.split()[0].lower() if text.strip() else ""
        if first_token == "/id" or first_token.startswith("/id@"):
            return

        user = update.effective_user
        chat = update.effective_chat
        if not self.access.is_allowed(
            user.id if user else None, chat.id if chat else None
        ):
            raise ApplicationHandlerStop

    def _is_owner(self, update: Update) -> bool:
        user = update.effective_user
        return bool(user and self.access.is_owner(user.id))

    async def _require_owner(self, update: Update) -> bool:
        if self._is_owner(update):
            return True
        await self._reply_text(update, "این دستور فقط برای مالک ربات فعال است.")
        return False

    # ---------------------------------------------------------------- ابزار ارسال

    def _lock_for(self, chat_id: int) -> asyncio.Lock:
        # ساخت قفل بدون await ممکن است؛ دیکشنری در عمل از حلقهٔ رویداد لمس می‌شود
        if chat_id not in self._locks:
            self._locks[chat_id] = asyncio.Lock()
        return self._locks[chat_id]

    async def _call_with_retry(self, method: Any, **kwargs: Any) -> Any:
        """فراخوانی متد API با تلاش مجدد محدود روی خطاهای گذرا."""
        delay = 1.0
        for attempt in range(3):
            try:
                return await method(**kwargs)
            except RetryAfter as exc:
                wait = min(float(getattr(exc, "retry_after", 1) or 1) + 0.5, 15.0)
                log.warning("محدودیت نرخ API؛ تلاش مجدد پس از %.1f ثانیه", wait)
                await asyncio.sleep(wait)
            except (TimedOut, NetworkError) as exc:
                if attempt == 2:
                    raise
                log.warning("خطای شبکه (%s)؛ تلاش مجدد…", exc)
                await asyncio.sleep(delay)
                delay *= 2
        return await method(**kwargs)

    async def _reply_text(
        self, update: Update, text: str, reply_markup: Any = None
    ) -> None:
        """پاسخ متنی (با برش پیام‌های بلند) به پیام کاربر."""
        message = update.message
        if message is None:
            return
        for index, chunk in enumerate(split_message(text)):
            kwargs: dict[str, Any] = {"text": chunk}
            if index == 0 and reply_markup is not None:
                kwargs["reply_markup"] = reply_markup
            await message.reply_text(**kwargs)

    async def _safe_reply_text(self, update: Update, text: str) -> None:
        with contextlib.suppress(Exception):
            await self._reply_text(update, text)

    def _active_model_label(self, chat_id: int) -> str:
        if self.settings.api_key:
            return self.settings.api_model
        return self.memory.get_model(chat_id, self.settings.model_name)

    def _stats_text(self, chat_id: int) -> str:
        stats = self.memory.get_stats(chat_id)
        persona = get_persona(stats["persona_id"])
        lines = [
            "وضعیت گفت‌وگوی این چت:",
            f"- شخصیت فعال: {persona.name}",
            f"- تعداد نوبت‌های گفتگو: {stats['turns']}",
            f"- نکات ماندگار ذخیره‌شده: {stats['facts_count']}",
            f"- مدل فعال: {self._active_model_label(chat_id)}",
        ]
        if stats["has_custom_prompt"]:
            lines.append("- پرامپت سفارشی مالک فعال است.")
        if stats["model_override"]:
            lines.append(f"- مدل جایگزین این چت: {stats['model_override']}")
        return "\n".join(lines)

    @staticmethod
    def _help_text() -> str:
        return (
            "راهنمای دستورات ShayanChat (نسخهٔ جدی)\n\n"
            "/start — معرفی ربات و وضعیت فعال\n"
            "/help — همین راهنما\n"
            "/new — آغاز گفت‌وگوی جدید (پاک‌کردن تاریخچه همین چت)\n"
            "/persona — انتخاب شخصیت حرفه‌ای (دستیار، مهندس نرم‌افزار، پژوهشگر، خلاصه)\n"
            "/persona custom <متن> — تعیین پرامپت سفارشی (فقط مالک ربات)\n"
            "/model — نمایش مدل فعال\n"
            "/model <نام مدل> — تعیین مدل این چت (فقط مالک ربات)\n"
            "/model default — بازگشت به مدل پیش‌فرض\n"
            "/history — وضعیت و خلاصهٔ تاریخچه گفتگو\n"
            "/export — دریافت تاریخچه به‌صورت فایل JSON (فقط گفت‌وگوی خصوصی)\n"
            "/undo — واگرد آخرین نوبت گفتگو\n"
            "/remember <متن> — ذخیرهٔ نکتهٔ ماندگار برای گفتگوهای بعدی\n"
            "/memories — نمایش نکات ماندگار\n"
            "/forget <شماره یا متن> — حذف نکتهٔ ماندگار\n"
            "/id — نمایش شناسهٔ عددی کاربر و چت\n\n"
            "پیام متنی بفرستید تا پاسخ داده شود. در گروه‌ها ربات فقط وقتی پاسخ "
            "می‌دهد که به پیام او پاسخ دهید یا او را با نام کاربری‌اش خطاب کنید.\n"
            "فایل متنی (.txt ،.md ، کد و…) و عکس هم پشتیبانی می‌شود."
        )

    def _personas_keyboard(self) -> InlineKeyboardMarkup:
        rows = [
            [InlineKeyboardButton(f"{p.icon} {p.name}", callback_data=f"persona:{p.id}")]
            for p in list_personas()
        ]
        return InlineKeyboardMarkup(rows)

    # ---------------------------------------------------------------- دستورات

    async def cmd_start(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        chat_id = update.effective_chat.id
        session = self.memory.get_or_create_session(chat_id)
        persona = get_persona(session.persona_id)
        keyboard = [
            [
                InlineKeyboardButton("گفت‌وگوی جدید", callback_data="btn_new_chat"),
                InlineKeyboardButton("انتخاب شخصیت", callback_data="btn_personas"),
            ],
            [
                InlineKeyboardButton("وضعیت گفتگو", callback_data="btn_stats"),
                InlineKeyboardButton("راهنما", callback_data="btn_help"),
            ],
        ]
        text = (
            "دستیار هوشمند ShayanChat در خدمت شماست.\n\n"
            "این ربات نسخهٔ جدی یک دستیار هوش مصنوعی است: پاسخ‌ها دقیق و "
            "رسمی‌اند، گفتگوها با حافظهٔ ماندگار ادامه پیدا می‌کنند و "
            "هیچ دستور طنز یا حالت شوخی در آن وجود ندارد.\n\n"
            f"شخصیت فعال: {persona.name}\n"
            f"مدل فعال: {self._active_model_label(chat_id)}\n\n"
            "برای راهنمای دستورات /help را بفرستید؛ برای شروع گفتگو کافی است پیام بنویسید."
        )
        await self._reply_text(update, text, reply_markup=InlineKeyboardMarkup(keyboard))

    async def cmd_help(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        await self._reply_text(update, self._help_text())

    async def cmd_reset(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        chat_id = update.effective_chat.id
        self.memory.clear(chat_id)
        await self._reply_text(update, "تاریخچهٔ این گفتگو پاک شد و موضوع جدید آغاز می‌شود.")

    async def cmd_persona(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        chat_id = update.effective_chat.id
        args = context.args or []

        if args and args[0].lower() == "custom":
            if not await self._require_owner(update):
                return
            prompt = " ".join(args[1:]).strip()
            if len(prompt) < 10:
                await self._reply_text(
                    update,
                    "متن پرامپت سفارشی کوتاه است.\n"
                    "کاربرد: /persona custom <دستور کامل برای دستیار>",
                )
                return
            self.memory.set_custom_prompt(chat_id, prompt)
            await self._reply_text(
                update,
                "پرامپت سفارشی این چت فعال شد.\n"
                "توجه: قواعد پایهٔ نسخهٔ جدی (لحن رسمی و بدون شوخی) همچنان اعمال می‌شود.",
            )
            return

        if args:
            persona_id = args[0].strip().lower()
            if persona_id not in PERSONAS:
                available = "، ".join(f"{p.id} ({p.name})" for p in list_personas())
                await self._reply_text(
                    update, f"شخصیت «{args[0]}» وجود ندارد.\nشخصیت‌های موجود: {available}"
                )
                return
            self.memory.set_persona(chat_id, persona_id)
            persona = get_persona(persona_id)
            await self._reply_text(
                update, f"شخصیت فعال تغییر کرد: {persona.name}\n{persona.description}"
            )
            return

        await self._reply_text(
            update, "شخصیت گفتگو را انتخاب کنید:", reply_markup=self._personas_keyboard()
        )

    async def cmd_model(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        chat_id = update.effective_chat.id
        args = context.args or []
        current = self._active_model_label(chat_id)

        if not args:
            override = self.memory.get_stats(chat_id)["model_override"]
            text = f"مدل فعال این چت: {current}"
            if self.settings.api_key:
                text += "\nمنبع فعال: API ابری؛ مدل محلی در صورت خطای API به کار می‌رود."
            if override:
                text += f"\nمدل جایگزین (Ollama): {override}"
            text += "\n\nتغییر مدل فقط برای مالک ربات: /model <نام مدل> یا /model default"
            await self._reply_text(update, text)
            return

        if not await self._require_owner(update):
            return

        name = args[0].strip()
        if name.lower() == "default":
            self.memory.set_model(chat_id, None)
            await self._reply_text(
                update, f"مدل این چت به پیش‌فرض بازگشت: {self.settings.model_name}"
            )
            return

        if not self.settings.api_key:
            models = await get_available_models(self.settings.ollama_host)
            if models and name not in models:
                await self._reply_text(
                    update,
                    f"مدل «{name}» در Ollama یافت نشد.\n"
                    f"مدل‌های موجود: {', '.join(models[:20])}",
                )
                return
        self.memory.set_model(chat_id, name)
        await self._reply_text(update, f"مدل این چت تغییر کرد: {name}")

    async def cmd_history(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        chat_id = update.effective_chat.id
        text = self._stats_text(chat_id)
        history = self.memory.get_history(chat_id)
        if history:
            text += "\n\nآخرین پیام‌ها:"
            for msg in history[-6:]:
                who = "کاربر" if msg.role == "user" else "دستیار"
                preview = msg.content.replace("\n", " ").strip()
                if len(preview) > 200:
                    preview = preview[:200] + "…"
                text += f"\n- {who}: {preview}"
        await self._reply_text(update, text)

    async def cmd_export(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        chat = update.effective_chat
        if getattr(chat, "type", "private") != "private":
            await self._reply_text(
                update, "خروجی تاریخچه فقط در گفت‌وگوی خصوصی صادر می‌شود."
            )
            return
        history = self.memory.get_history(chat.id)
        if not history:
            await self._reply_text(update, "در این گفتگو هنوز پیامی ثبت نشده است.")
            return
        payload = {
            "chat_id": chat.id,
            "exported_at": datetime.now(UTC).isoformat(),
            "messages": [
                {"role": m.role, "content": m.content, "timestamp": m.timestamp}
                for m in history
            ],
        }
        raw = json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8")
        await update.message.reply_document(
            document=InputFile(io.BytesIO(raw), filename="chat-history.json"),
            caption="تاریخچهٔ گفتگو (JSON)",
        )

    async def cmd_undo(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        removed = self.memory.remove_last_turn(update.effective_chat.id)
        if removed:
            await self._reply_text(update, "آخرین نوبت گفتگو واگرد شد.")
        else:
            await self._reply_text(update, "نوبتی برای واگرد وجود ندارد.")

    async def cmd_id(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        user = update.effective_user
        chat = update.effective_chat
        await self._reply_text(
            update,
            f"شناسهٔ کاربر: {user.id if user else '—'}\n"
            f"شناسهٔ چت: {chat.id if chat else '—'}\n"
            f"نوع چت: {getattr(chat, 'type', '—')}",
        )

    async def cmd_remember(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        fact = " ".join(context.args or []).strip()
        if not fact:
            await self._reply_text(
                update,
                "متن نکته را بنویسید.\nکاربرد: /remember نام من شایان است",
            )
            return
        status = self.memory.add_fact(update.effective_chat.id, fact)
        replies = {
            "added": "نکته ذخیره شد و در گفتگوهای بعدی در نظر گرفته می‌شود.",
            "duplicate": "این نکته قبلاً ذخیره شده است.",
            "full": "سقف نکات ماندگار پر شده است؛ با /forget یک نکته را حذف کنید.",
        }
        await self._reply_text(update, replies[status])

    async def cmd_memories(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        facts = self.memory.get_facts(update.effective_chat.id)
        if not facts:
            await self._reply_text(update, "نکتهٔ ماندگاری ذخیره نشده است.")
            return
        lines = ["نکات ماندگار این گفتگو:"]
        lines += [f"{i}. {fact}" for i, fact in enumerate(facts, start=1)]
        lines.append("\nبرای حذف: /forget <شماره>")
        await self._reply_text(update, "\n".join(lines))

    async def cmd_forget(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        key = " ".join(context.args or []).strip()
        if not key:
            await self._reply_text(update, "کاربرد: /forget <شماره یا متن دقیق نکته>")
            return
        removed = self.memory.forget_fact(update.effective_chat.id, key)
        if removed is None:
            await self._reply_text(update, "نکته‌ای با این مشخصات یافت نشد.")
        else:
            await self._reply_text(update, f"نکته حذف شد: {removed}")

    # ---------------------------------------------------------------- دکمه‌ها

    async def handle_callback(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        query = update.callback_query
        if query is None:
            return
        chat = update.effective_chat
        chat_id = chat.id if chat else 0
        data = query.data or ""
        with contextlib.suppress(Exception):
            await query.answer()

        if data == "btn_new_chat":
            self.memory.clear(chat_id)
            await self._edit_callback_safe(query, "گفت‌وگوی جدید آغاز شد. پیام خود را بفرستید.")
        elif data == "btn_personas":
            await self._edit_callback_safe(
                query, "شخصیت گفتگو را انتخاب کنید:", reply_markup=self._personas_keyboard()
            )
        elif data == "btn_help":
            await self._edit_callback_safe(query, self._help_text())
        elif data == "btn_stats":
            await self._edit_callback_safe(query, self._stats_text(chat_id))
        elif data.startswith("persona:"):
            persona = PERSONAS.get(data.split(":", 1)[1])
            if persona is not None:
                self.memory.set_persona(chat_id, persona.id)
                await self._edit_callback_safe(
                    query, f"شخصیت فعال تغییر کرد: {persona.name}\n{persona.description}"
                )

    async def _edit_callback_safe(
        self, query: Any, text: str, reply_markup: Any = None
    ) -> None:
        try:
            await query.edit_message_text(text=text, reply_markup=reply_markup)
        except Exception as exc:
            log.debug("ویرایش پیام دکمه ناموفق بود: %s", exc)

    # ---------------------------------------------------------------- پیام‌ها

    async def _get_bot_identity(self, context: ContextTypes.DEFAULT_TYPE) -> tuple[str | None, int | None]:
        bot = context.bot
        username = self._bot_username or getattr(bot, "username", None)
        bot_id = self._bot_id or getattr(bot, "id", None)
        if username is None:
            with contextlib.suppress(Exception):
                me = await bot.get_me()
                username = me.username
                bot_id = me.id
                self._bot_username = username
                self._bot_id = bot_id
        return username, bot_id

    @staticmethod
    def _strip_bot_mention(text: str, bot_username: str | None) -> str:
        if not bot_username:
            return text.strip()
        pattern = re.compile(re.escape("@" + bot_username), re.IGNORECASE)
        return pattern.sub("", text).strip()

    @staticmethod
    def _group_addressing(
        text: str, bot_username: str | None, is_reply_to_bot: bool
    ) -> tuple[bool, str]:
        if is_reply_to_bot:
            return True, text.strip()
        if bot_username and ("@" + bot_username).lower() in text.lower():
            return True, ShayanChatBot._strip_bot_mention(text, bot_username)
        return False, text

    async def handle_text_message(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        message = update.message
        if message is None or not message.text:
            return
        sender = message.from_user
        if sender is not None and getattr(sender, "is_bot", False):
            return
        chat = update.effective_chat
        if chat is None:
            return
        if not self.access.is_allowed(sender.id if sender else None, chat.id):
            return

        text = message.text
        if getattr(chat, "type", "private") != "private":
            bot_username, bot_id = await self._get_bot_identity(context)
            reply_to = message.reply_to_message
            is_reply_to_bot = bool(
                reply_to is not None
                and reply_to.from_user is not None
                and bot_id is not None
                and reply_to.from_user.id == bot_id
            )
            addressed, text = self._group_addressing(text, bot_username, is_reply_to_bot)
            if not addressed:
                return

        text = text.strip()
        if not text:
            return
        await self._reply_with_lock(update, context, text)

    async def handle_photo(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        message = update.message
        if message is None or not message.photo:
            return
        chat = update.effective_chat
        if chat is None:
            return
        sender = message.from_user
        if sender is not None and getattr(sender, "is_bot", False):
            return
        if not self.access.is_allowed(sender.id if sender else None, chat.id):
            return

        caption = (message.caption or "").strip()
        if getattr(chat, "type", "private") != "private":
            bot_username, bot_id = await self._get_bot_identity(context)
            reply_to = message.reply_to_message
            is_reply_to_bot = bool(
                reply_to is not None
                and reply_to.from_user is not None
                and bot_id is not None
                and reply_to.from_user.id == bot_id
            )
            addressed, caption = self._group_addressing(caption, bot_username, is_reply_to_bot)
            if not addressed:
                return

        try:
            telegram_file = await message.photo[-1].get_file()
            raw = await telegram_file.download_as_bytearray()
        except Exception as exc:
            log.warning("دانلود عکس ناموفق بود: %s", exc)
            await self._safe_reply_text(update, "دریافت تصویر ناموفق بود؛ دوباره تلاش کنید.")
            return
        image_b64 = base64.b64encode(bytes(raw)).decode("ascii")
        user_text = caption or "این تصویر را تحلیل و توصیف کنید."
        await self._reply_with_lock(update, context, user_text, images=[image_b64], use_vision=True)

    async def handle_document(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        message = update.message
        if message is None or message.document is None:
            return
        chat = update.effective_chat
        if chat is None:
            return
        sender = message.from_user
        if sender is not None and getattr(sender, "is_bot", False):
            return
        if not self.access.is_allowed(sender.id if sender else None, chat.id):
            return

        caption = (message.caption or "").strip()
        if getattr(chat, "type", "private") != "private":
            bot_username, bot_id = await self._get_bot_identity(context)
            reply_to = message.reply_to_message
            is_reply_to_bot = bool(
                reply_to is not None
                and reply_to.from_user is not None
                and bot_id is not None
                and reply_to.from_user.id == bot_id
            )
            addressed, caption = self._group_addressing(caption, bot_username, is_reply_to_bot)
            if not addressed:
                return

        document = message.document
        filename = getattr(document, "file_name", None) or "فایل"
        suffix = Path(filename).suffix.lower()
        mime = getattr(document, "mime_type", None) or ""
        is_text_like = suffix in TEXT_FILE_SUFFIXES or mime.startswith("text/") or mime == "application/json"
        if not is_text_like:
            await self._safe_reply_text(
                update,
                "در نسخهٔ فعلی فقط فایل متنی پشتیبانی می‌شود "
                "(.txt ،.md ،.json ،.csv و فایل‌های کد).",
            )
            return
        if (getattr(document, "file_size", 0) or 0) > MAX_DOCUMENT_BYTES:
            await self._safe_reply_text(update, "حجم فایل بیش از حد مجاز است.")
            return

        try:
            telegram_file = await document.get_file()
            raw = await telegram_file.download_as_bytearray()
        except Exception as exc:
            log.warning("دانلود فایل ناموفق بود: %s", exc)
            await self._safe_reply_text(update, "دریافت فایل ناموفق بود؛ دوباره تلاش کنید.")
            return

        content = bytes(raw).decode("utf-8", errors="replace")
        truncated = len(content) > self.settings.max_file_chars
        if truncated:
            content = content[: self.settings.max_file_chars]
        user_text = caption or "محتوای فایل پیوست را بررسی کنید."
        user_text += f"\n\n--- محتوای فایل «{filename}» ---\n{content}"
        if truncated:
            user_text += "\n[بخش پایانی فایل به دلیل سقف طول حذف شد.]"
        await self._reply_with_lock(update, context, user_text)

    # ---------------------------------------------------------------- جریان پاسخ

    async def _reply_with_lock(
        self,
        update: Update,
        context: ContextTypes.DEFAULT_TYPE,
        user_text: str,
        *,
        images: list[str] | None = None,
        use_vision: bool = False,
    ) -> None:
        chat_id = update.effective_chat.id
        lock = self._lock_for(chat_id)
        if lock.locked():
            await self._safe_reply_text(
                update, "درخواست شما در صف پردازش قرار گرفت؛ لطفاً کمی صبر کنید."
            )
        async with lock:
            self.memory.add_user_message(chat_id, user_text)
            messages = self.memory.get_messages_for_llm(chat_id)
            if images:
                self._attach_images(messages, images)
            await self._stream_reply(update, context, chat_id, messages, use_vision=use_vision)

    @staticmethod
    def _attach_images(messages: list[dict[str, Any]], images: list[str]) -> None:
        for message in reversed(messages):
            if message.get("role") == "user":
                message["images"] = list(images)
                return

    async def _typing_loop(
        self, context: ContextTypes.DEFAULT_TYPE, chat_id: int, stop: asyncio.Event
    ) -> None:
        while not stop.is_set():
            with contextlib.suppress(Exception):
                await context.bot.send_chat_action(chat_id=chat_id, action=ChatAction.TYPING)
            with contextlib.suppress(asyncio.TimeoutError):
                await asyncio.wait_for(stop.wait(), timeout=4.0)

    def _error_text(self, exc: BaseException, model: str) -> str:
        if isinstance(exc, OllamaModelNotFoundError):
            return (
                f"مدل «{model}» در موتور مدل یافت نشد. "
                "آن را دریافت کنید یا با دستور /model مدل دیگری انتخاب کنید."
            )
        if isinstance(exc, OllamaConnectionError):
            return "ارتباط با موتور مدل برقرار نشد. لطفاً کمی بعد دوباره تلاش کنید."
        if isinstance(exc, OllamaTimeoutError):
            return str(exc)
        if isinstance(exc, LLMError):
            return f"خطایی در تولید پاسخ رخ داد: {str(exc)[:500]}"
        return "خطایی رخ داد. لطفاً دوباره تلاش کنید."

    async def _stream_reply(
        self,
        update: Update,
        context: ContextTypes.DEFAULT_TYPE,
        chat_id: int,
        messages: list[dict[str, Any]],
        *,
        use_vision: bool = False,
    ) -> None:
        bot = update.get_bot()
        message = update.message
        chat = update.effective_chat
        is_group = getattr(chat, "type", "private") != "private"

        if use_vision and self.settings.vision_model:
            ollama_model = self.settings.vision_model
            api_model = self.settings.vision_model
        else:
            ollama_model = self.memory.get_model(chat_id, self.settings.model_name)
            api_model = self.settings.api_model

        placeholder = None
        with contextlib.suppress(Exception):
            placeholder = await self._call_with_retry(
                bot.send_message,
                chat_id=chat_id,
                text=STREAM_PLACEHOLDER,
                reply_to_message_id=(message.message_id if (is_group and message) else None),
            )

        received: list[str] = []
        assistant_saved = False

        async def fail(exc: BaseException) -> None:
            partial = tidy_markdown(extract_thinking("".join(received))[1]).strip()
            if partial:
                self.memory.add_assistant_message(chat_id, partial)
                full = partial + "\n\nپاسخ به‌صورت ناقص متوقف شد. برای ادامه، پیام خود را دوباره بفرستید."
                await self._deliver(bot, chat_id, placeholder, full, message, is_group)
            else:
                self.memory.pop_last_user_message(chat_id)
                await self._deliver(
                    bot, chat_id, placeholder, self._error_text(exc, ollama_model), message, is_group
                )

        stop_typing = asyncio.Event()
        typing_task = asyncio.create_task(self._typing_loop(context, chat_id, stop_typing))
        stream_meta: dict[str, Any] = {}
        started_at = asyncio.get_running_loop().time()
        stream = stream_generate(
            host=self.settings.ollama_host,
            model=ollama_model,
            messages=messages,
            temperature=self.settings.temperature,
            top_p=self.settings.top_p,
            max_tokens=self.settings.max_tokens,
            num_ctx=self.settings.num_ctx,
            timeout=self.settings.llm_timeout,
            keep_alive=self.settings.ollama_keep_alive,
            api_key=self.settings.api_key,
            api_base_url=self.settings.api_base_url,
            api_model=api_model,
            meta=stream_meta,
            max_continuations=self.settings.stream_max_continuations,
        )
        try:
            loop = asyncio.get_running_loop()
            stream_iter = stream.__aiter__()
            last_edit_at = 0.0
            last_preview = ""
            first_seen = False
            while True:
                total = float(self.settings.stream_total_timeout)
                if total > 0 and loop.time() - started_at >= total:
                    raise OllamaTimeoutError(
                        f"تولید پاسخ بیش از {int(total)} ثانیه طول کشید و متوقف شد."
                    )
                if not first_seen and self.settings.stream_first_token_timeout > 0:
                    wait: float | None = float(self.settings.stream_first_token_timeout)
                elif first_seen and self.settings.stream_stall_timeout > 0:
                    wait = float(self.settings.stream_stall_timeout)
                else:
                    wait = None
                try:
                    if wait:
                        delta = await asyncio.wait_for(stream_iter.__anext__(), timeout=wait)
                    else:
                        delta = await stream_iter.__anext__()
                except StopAsyncIteration:
                    break
                except TimeoutError:
                    if not first_seen:
                        raise OllamaTimeoutError(
                            "مدل در مهلت مقرر هیچ تکه‌ای از پاسخ را تحویل نداد؛ "
                            "احتمالاً بارگذاری مدل کامل نشده یا مدل پاسخ نمی‌دهد."
                        ) from None
                    raise OllamaTimeoutError(
                        "جریان پاسخ مدل متوقف شد؛ پیام ناقص حفظ شده است."
                    ) from None
                first_seen = True
                received.append(delta)

                if placeholder is None:
                    continue
                now = loop.time()
                if now - last_edit_at < STREAM_EDIT_INTERVAL:
                    continue
                preview = strip_thinking_partial("".join(received))
                if not preview or preview == last_preview or len(preview) > MAX_CHUNK_SIZE:
                    continue
                last_edit_at = now
                last_preview = preview
                await self._edit_message_safe(bot, chat_id, placeholder.message_id, preview)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            log.warning("جریان پاسخ ناموفق بود: %s", exc)
            await fail(exc)
            return
        finally:
            stop_typing.set()
            typing_task.cancel()
            with contextlib.suppress(Exception):
                await stream.aclose()

        thinking, answer = extract_thinking("".join(received))
        answer = tidy_markdown(answer)
        if not answer.strip():
            await fail(LLMError("پاسخ خالی از مدل دریافت شد"))
            return

        self.memory.add_assistant_message(chat_id, answer)
        assistant_saved = True
        full_reply = format_response_with_thinking(
            answer=answer,
            thinking=thinking,
            show_thinking=self.settings.show_thinking,
        )
        if self.settings.show_speed_stats:
            elapsed = max(asyncio.get_running_loop().time() - started_at, 0.001)
            eval_count = stream_meta.get("eval_count")
            if isinstance(eval_count, int) and eval_count > 0:
                full_reply += f"\n\nسرعت تولید: {eval_count / elapsed:.1f} توکن بر ثانیه"
        await self._deliver(bot, chat_id, placeholder, full_reply, message, is_group)
        _ = assistant_saved  # برای خوانایی وضعیت ذخیره در مسیر خطا نگه داشته شده است

    async def _deliver(
        self,
        bot: Any,
        chat_id: int,
        placeholder: Any | None,
        text: str,
        original_message: Any | None,
        is_group: bool,
    ) -> None:
        chunks = split_message(text)
        delivered_first = False
        if placeholder is not None and chunks:
            delivered_first = await self._edit_message_safe(
                bot, chat_id, placeholder.message_id, chunks[0]
            )
            chunks = chunks[1:] if delivered_first else chunks
        for index, chunk in enumerate(chunks):
            reply_to = None
            if index == 0 and is_group and original_message is not None:
                reply_to = original_message.message_id
            with contextlib.suppress(Exception):
                await self._call_with_retry(
                    bot.send_message,
                    chat_id=chat_id,
                    text=chunk,
                    reply_to_message_id=reply_to,
                )

    async def _edit_message_safe(
        self, bot: Any, chat_id: int, message_id: int, text: str
    ) -> bool:
        try:
            await self._call_with_retry(
                bot.edit_message_text, chat_id=chat_id, message_id=message_id, text=text
            )
            return True
        except Exception as exc:
            log.debug("ویرایش پیام ناموفق بود: %s", exc)
            return False

    # ---------------------------------------------------------------- خطای کلی

    async def handle_error(self, update: object, context: ContextTypes.DEFAULT_TYPE) -> None:
        log.error("خطای پیش‌بینی‌نشده در هندلر", exc_info=context.error)
        chat_id = None
        if isinstance(update, Update) and update.effective_chat is not None:
            chat_id = update.effective_chat.id
        if chat_id is not None:
            with contextlib.suppress(Exception):
                await context.bot.send_message(
                    chat_id=chat_id,
                    text="خطایی رخ داد. لطفاً دوباره تلاش کنید.",
                )
