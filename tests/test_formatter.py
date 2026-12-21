"""تست قالب‌بندی و برش پیام‌ها (سازگار با سقف ۴۰۹۶ کاراکتری بله/تلگرام)."""

from src.formatter import format_response_with_thinking, split_message, tidy_markdown


def test_short_message_single_chunk():
    assert split_message("سلام") == ["سلام"]


def test_long_text_chunks_within_limit():
    text = "\n".join(f"خط {i} متن نسبتاً طولانی برای آزمون برش پیام" for i in range(200))
    chunks = split_message(text, max_size=300)
    assert len(chunks) > 1
    assert all(len(chunk) <= 300 for chunk in chunks)


def test_code_block_fence_stays_balanced():
    code = "```python\n" + "\n".join(f"x_{i} = {i}" for i in range(100)) + "\n```"
    text = "نتیجه:\n" + code
    chunks = split_message(text, max_size=120)
    assert all(len(chunk) <= 120 for chunk in chunks)
    for chunk in chunks:
        assert chunk.count("```") % 2 == 0, chunk


def test_tidy_markdown_keeps_code_block():
    text = "عنوان\n\n\n##\nمتن  \n\n```\n## داخل کد دست‌نخورده\n\n\n```\n"
    cleaned = tidy_markdown(text)
    assert "## داخل کد دست‌نخورده" in cleaned
    # بیرون بلوک کد، خطوط سفیدِ اضافه جمع می‌شود؛ داخل کد دست‌نخورده می‌ماند
    assert cleaned.startswith("عنوان\n\nمتن")
    assert "دست‌نخورده\n\n\n```" in cleaned


def test_thinking_hidden_by_default():
    assert format_response_with_thinking("پاسخ", "استدلال", show_thinking=False) == "پاسخ"
    shown = format_response_with_thinking("پاسخ", "استدلال", show_thinking=True)
    assert "بخش استدلال مدل" in shown
    assert shown.endswith("پاسخ")
