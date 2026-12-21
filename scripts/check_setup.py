"""
چک‌اپ اتصال ShayanChat قبل از اجرای ربات.

اجرا روی ماشینی که ربات قرار است آنجا بالا بیاید:
    python scripts/check_setup.py

موارد بررسی: وجود توکن پلتفرم در .env، اعتبار آدرس API و پاسخ getMe از
بله/تلگرام، و در دسترس بودن موتور مدل (Ollama یا API ابری).
توکن هیچ‌وقت کامل چاپ نمی‌شود.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import httpx  # noqa: E402

from src.chat_bot import ShayanChatBot  # noqa: E402
from src.config import get_settings  # noqa: E402
from src.memory import MemoryManager  # noqa: E402


def mask_token(token: str) -> str:
    if len(token) <= 10:
        return "***"
    return f"{token[:6]}…{token[-4:]}"


def check(ok: bool, label: str, detail: str = "") -> bool:
    mark = "✅" if ok else "❌"
    suffix = f" — {detail}" if detail else ""
    print(f"{mark} {label}{suffix}")
    return ok


def main() -> int:
    print("=== چک‌اپ ShayanChat ===")
    settings = get_settings()
    all_ok = True

    all_ok &= check(
        bool(settings.bot_token),
        f"توکن {settings.token_env_name} در .env تنظیم شده",
        mask_token(settings.bot_token) if settings.bot_token else "خالی است!",
    )
    print(f"ℹ️  پلتفرم: {settings.platform_label} | آدرس API: {settings.bot_base_url}")

    # ساخت Application یعنی اعتبارسنجی فرمت توکن و آدرس پایه بدون شبکه
    try:
        service = ShayanChatBot(
            settings=settings,
            memory=MemoryManager(state_dir=settings.state_dir),
        )
        service.build_application()
        all_ok &= check(True, "ساخت Application با توکن و آدرس پایه پلتفرم")
    except Exception as exc:
        all_ok &= check(False, "ساخت Application", str(exc)[:200])

    # getMe روی API پلتفرم (بله: tapi.bale.ai / تلگرام: api.telegram.org)
    if settings.bot_token:
        url = f"{settings.bot_base_url}{settings.bot_token}/getMe"
        try:
            res = httpx.get(url, timeout=15)
            data = res.json()
            me = data.get("result") or {}
            all_ok &= check(
                bool(data.get("ok")),
                f"getMe از API {settings.platform_label}",
                f"@{me.get('username')} ({me.get('first_name')})"
                if data.get("ok")
                else str(data.get("description"))[:200],
            )
        except Exception as exc:
            safe = str(exc).replace(settings.bot_token, "***")
            all_ok &= check(False, f"getMe از API {settings.platform_label}", safe[:200])

    # موتور مدل
    if settings.api_key:
        all_ok &= check(True, "API ابری تنظیم شده", settings.api_model)
    else:
        try:
            res = httpx.get(f"{settings.ollama_host}/api/tags", timeout=5)
            names = [m.get("name", "") for m in (res.json().get("models") or [])]
            installed = any(
                settings.model_name.split(":")[0] in name or name in settings.model_name
                for name in names
            )
            all_ok &= check(
                res.status_code == 200 and installed,
                f"Ollama در دسترس و مدل «{settings.model_name}» نصب است",
                f"مدل‌های نصب‌شده: {', '.join(names[:8]) or 'هیچ‌کدام'}",
            )
            if res.status_code == 200 and not installed:
                print(f"ℹ️  برای دریافت مدل: ollama pull {settings.model_name}")
        except Exception as exc:
            all_ok &= check(
                False,
                f"اتصال به Ollama در {settings.ollama_host}",
                f"{exc} — ollama serve را اجرا کنید یا API_KEY ابری بگذارید",
            )

    print("=== نتیجه:", "همه‌چیز آماده است؛ python bot.py را اجرا کنید." if all_ok else "یک یا چند مورد بالا را اصلاح کنید. ===")
    return 0 if all_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
