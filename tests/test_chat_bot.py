"""تست هندلرهای ربات روی بله با مدل و API فیک (کاملاً آفلاین)."""

import asyncio
import base64
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

import src.chat_bot as chat_bot_module
from src.chat_bot import ShayanChatBot
from src.config import Settings
from src.llm import LLMError
from src.memory import MemoryManager

FAKE_TOKEN = "123456789:" + "A" * 35


def make_bot_service(tmp_path) -> tuple[ShayanChatBot, MemoryManager]:
    settings = Settings(
        BOT_PLATFORM="bale",
        BALE_BOT_TOKEN=FAKE_TOKEN,
        STATE_DIR=str(tmp_path),
    )
    memory = MemoryManager(state_dir=str(tmp_path))
    return ShayanChatBot(settings=settings, memory=memory), memory


def make_fake_bot():
    return SimpleNamespace(
        send_message=AsyncMock(return_value=SimpleNamespace(message_id=99)),
        edit_message_text=AsyncMock(return_value=True),
        send_chat_action=AsyncMock(return_value=True),
        username="ShayanChatBot",
        id=999,
        get_me=AsyncMock(return_value=SimpleNamespace(username="ShayanChatBot", id=999)),
    )


def make_update(bot, *, text="سلام", chat_type="private", chat_id=222, user_id=111, caption=None):
    message = SimpleNamespace(
        text=text,
        caption=caption,
        photo=None,
        document=None,
        message_id=5,
        from_user=SimpleNamespace(id=user_id, is_bot=False),
        reply_to_message=None,
        date=None,
        reply_text=AsyncMock(),
        reply_document=AsyncMock(),
    )
    update = SimpleNamespace(
        message=message,
        effective_message=message,
        effective_chat=SimpleNamespace(id=chat_id, type=chat_type),
        effective_user=SimpleNamespace(id=user_id),
        callback_query=None,
        get_bot=lambda: bot,
    )
    return update


def make_context(bot, args=None):
    return SimpleNamespace(args=args or [], bot=bot)


def test_build_application_uses_bale_base_url(tmp_path):
    service, _ = make_bot_service(tmp_path)
    app = service.build_application()
    assert app.bot.base_url == f"https://tapi.bale.ai/bot{FAKE_TOKEN}"
    assert app.bot.base_file_url == f"https://tapi.bale.ai/file/bot{FAKE_TOKEN}"


@pytest.mark.asyncio
async def test_precheck_accepts_type_handler_context(tmp_path):
    service, _ = make_bot_service(tmp_path)
    bot = make_fake_bot()
    update = make_update(bot)

    await service._precheck(update, make_context(bot))


@pytest.mark.asyncio
async def test_start_and_help_are_serious(tmp_path):
    service, _ = make_bot_service(tmp_path)
    bot = make_fake_bot()
    update = make_update(bot)

    await service.cmd_start(update, make_context(bot))
    start_text = update.message.reply_text.await_args_list[0].kwargs["text"]
    assert "نسخهٔ جدی" in start_text
    assert "/joke" not in start_text

    await service.cmd_help(update, make_context(bot))
    help_text = update.message.reply_text.await_args_list[-1].kwargs["text"]
    assert "/joke" not in help_text
    assert "دلقک" not in help_text
    assert "مسابقه" not in help_text
    assert "/remember" in help_text
    assert "/persona" in help_text


@pytest.mark.asyncio
async def test_text_message_streams_saves_and_uses_serious_prompt(tmp_path, monkeypatch):
    service, memory = make_bot_service(tmp_path)
    bot = make_fake_bot()
    captured: dict = {}

    async def fake_stream(*args, **kwargs):
        captured.update(kwargs)
        captured["messages"] = kwargs["messages"]
        yield "پاسخ "
        yield "آزمایشی"

    monkeypatch.setattr(chat_bot_module, "stream_generate", fake_stream)
    update = make_update(bot, text="سلام")

    await service.handle_text_message(update, make_context(bot))
    await asyncio.sleep(0)

    history = memory.get_history(222)
    assert [(m.role, m.content) for m in history] == [
        ("user", "سلام"),
        ("assistant", "پاسخ آزمایشی"),
    ]
    system = captured["messages"][0]["content"]
    assert "قواعد ثابت این ربات (نسخهٔ جدی)" in system
    # پیش‌نمایش اولیه و متن نهایی با editMessageText روی بله می‌نشینند
    edited_texts = [call.kwargs["text"] for call in bot.edit_message_text.await_args_list]
    assert "پاسخ آزمایشی" in edited_texts


@pytest.mark.asyncio
async def test_failed_stream_pops_user_message(tmp_path, monkeypatch):
    service, memory = make_bot_service(tmp_path)
    bot = make_fake_bot()

    async def failing_stream(*args, **kwargs):
        raise LLMError("موتور در دسترس نیست")
        yield  # unreachable

    monkeypatch.setattr(chat_bot_module, "stream_generate", failing_stream)
    update = make_update(bot, text="سلام")

    await service.handle_text_message(update, make_context(bot))
    await asyncio.sleep(0)

    assert memory.get_history(222) == []
    sent_texts = [call.kwargs.get("text", "") for call in bot.edit_message_text.await_args_list]
    sent_texts += [call.kwargs.get("text", "") for call in bot.send_message.await_args_list]
    assert any("خطایی در تولید پاسخ" in text for text in sent_texts)


@pytest.mark.asyncio
async def test_persona_command(tmp_path):
    service, memory = make_bot_service(tmp_path)
    bot = make_fake_bot()
    update = make_update(bot)

    await service.cmd_persona(update, make_context(bot, args=[]))
    assert update.message.reply_text.await_args_list[-1].kwargs["reply_markup"] is not None

    await service.cmd_persona(update, make_context(bot, args=["coder"]))
    assert memory.get_or_create_session(222).persona_id == "coder"

    await service.cmd_persona(update, make_context(bot, args=["joker"]))
    error_text = update.message.reply_text.await_args_list[-1].kwargs["text"]
    assert "وجود ندارد" in error_text
    assert memory.get_or_create_session(222).persona_id == "coder"


@pytest.mark.asyncio
async def test_remember_flow(tmp_path):
    service, memory = make_bot_service(tmp_path)
    bot = make_fake_bot()
    update = make_update(bot)

    await service.cmd_remember(update, make_context(bot, args=["نام", "من", "شایان", "است"]))
    assert memory.get_facts(222) == ["نام من شایان است"]

    await service.cmd_memories(update, make_context(bot))
    assert "نام من شایان است" in update.message.reply_text.await_args_list[-1].kwargs["text"]

    await service.cmd_forget(update, make_context(bot, args=["1"]))
    assert memory.get_facts(222) == []


@pytest.mark.asyncio
async def test_photo_attaches_image_to_last_user_message(tmp_path, monkeypatch):
    service, memory = make_bot_service(tmp_path)
    bot = make_fake_bot()
    captured: dict = {}

    async def fake_stream(*args, **kwargs):
        captured["messages"] = kwargs["messages"]
        yield "تصویر یک گربه است."

    monkeypatch.setattr(chat_bot_module, "stream_generate", fake_stream)

    file_obj = SimpleNamespace(download_as_bytearray=AsyncMock(return_value=b"fakejpg"))
    photo_obj = SimpleNamespace(get_file=AsyncMock(return_value=file_obj))
    update = make_update(bot, text=None)
    update.message.photo = [photo_obj]

    await service.handle_photo(update, make_context(bot))
    await asyncio.sleep(0)

    expected = base64.b64encode(b"fakejpg").decode("ascii")
    assert captured["messages"][-1]["images"] == [expected]
    assert memory.get_history(222)[-1].content == "تصویر یک گربه است."


@pytest.mark.asyncio
async def test_post_init_schedules_auto_stop(tmp_path):
    """با RUN_DURATION_MINUTES>0 ربات باید خودش Application را متوقف کند
    (سناریوی GitHub Actions با سقف زمانی جاب)."""
    settings = Settings(
        BOT_PLATFORM="bale",
        BALE_BOT_TOKEN=FAKE_TOKEN,
        STATE_DIR=str(tmp_path),
        RUN_DURATION_MINUTES="0.0005",  # حدود ۰٫۰۳ ثانیه
    )
    service = ShayanChatBot(
        settings=settings, memory=MemoryManager(state_dir=str(tmp_path))
    )
    fake_bot = SimpleNamespace(
        get_me=AsyncMock(return_value=SimpleNamespace(username="ShayanChatBot", id=9)),
        set_my_commands=AsyncMock(return_value=True),
    )
    fake_app = SimpleNamespace(bot=fake_bot, stop_running=Mock())

    await service._post_init(fake_app)
    await asyncio.sleep(0.3)

    fake_app.stop_running.assert_called_once_with()
    assert service._bot_username == "ShayanChatBot"


def test_group_addressing():
    addressed, cleaned = ShayanChatBot._group_addressing(
        "سلام @ShayanChatBot چطوری؟", "ShayanChatBot", False
    )
    assert addressed is True
    assert cleaned == "سلام  چطوری؟"

    addressed, _ = ShayanChatBot._group_addressing("پیام عادی گروه", "ShayanChatBot", False)
    assert addressed is False

    addressed, cleaned = ShayanChatBot._group_addressing("ادامه بده", "ShayanChatBot", True)
    assert addressed is True
    assert cleaned == "ادامه بده"


@pytest.mark.asyncio
async def test_group_document_requires_bot_addressing(tmp_path):
    service, memory = make_bot_service(tmp_path)
    bot = make_fake_bot()
    file_obj = SimpleNamespace(download_as_bytearray=AsyncMock(return_value=b"hello"))
    document = SimpleNamespace(
        file_name="notes.txt",
        mime_type="text/plain",
        file_size=5,
        get_file=AsyncMock(return_value=file_obj),
    )
    update = make_update(bot, text=None, chat_type="group")
    update.message.document = document

    await service.handle_document(update, make_context(bot))

    document.get_file.assert_not_awaited()
    assert memory.get_history(222) == []


@pytest.mark.asyncio
async def test_group_document_is_processed_when_mentioned(tmp_path, monkeypatch):
    service, memory = make_bot_service(tmp_path)
    bot = make_fake_bot()
    captured: dict = {}

    async def fake_stream(*args, **kwargs):
        captured["messages"] = kwargs["messages"]
        yield "خلاصه"

    monkeypatch.setattr(chat_bot_module, "stream_generate", fake_stream)
    file_obj = SimpleNamespace(download_as_bytearray=AsyncMock(return_value=b"hello"))
    document = SimpleNamespace(
        file_name="notes.txt",
        mime_type="text/plain",
        file_size=5,
        get_file=AsyncMock(return_value=file_obj),
    )
    update = make_update(
        bot, text=None, chat_type="group", caption="@ShayanChatBot این فایل را خلاصه کن"
    )
    update.message.document = document

    await service.handle_document(update, make_context(bot))
    await asyncio.sleep(0)

    document.get_file.assert_awaited_once_with()
    assert captured["messages"][-1]["content"].startswith(
        "این فایل را خلاصه کن\n\n--- محتوای فایل"
    )
    assert memory.get_history(222)[0].content.startswith("این فایل را خلاصه کن")
