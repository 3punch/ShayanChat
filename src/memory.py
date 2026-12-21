"""
مدیریت حافظهٔ گفتگو (Multi-turn Context Memory).

هر چت نشست مستقل دارد: تاریخچهٔ پیام‌ها، شخصیت فعال، مدل جایگزین احتمالی
و واقعیت‌های ماندگار کاربر (/remember). فایل وضعیت روی دیسک با نوشتن امن
(فایل موقت + جایگزینی) ذخیره می‌شود؛ همان قرارداد IRCbot.

تفاوت با نسخهٔ طنز: فیلدهای mood و summary حذف شده‌اند و شخصیت ناشناختهٔ
ذخیره‌شده (مثل «joker») هنگام بارگذاری به «general» جدی برمی‌گردد.
"""

from __future__ import annotations

import json
import logging
import threading
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from src.personas import PERSONAS, SERIOUS_BASE_RULES, get_persona

log = logging.getLogger("bot.memory")


@dataclass
class ChatMessage:
    role: str  # "system" | "user" | "assistant"
    content: str
    timestamp: str = field(default_factory=lambda: datetime.now(UTC).isoformat())


# سقف تعداد واقعیت‌های ماندگار هر گفتگو (جلوگیری از تورم پرامپت سیستم)
MAX_FACTS_PER_SESSION = 20


@dataclass
class ChatSession:
    chat_id: int
    persona_id: str = "general"
    custom_system_prompt: str | None = None
    model_override: str | None = None
    messages: list[ChatMessage] = field(default_factory=list)
    facts: list[str] = field(default_factory=list)
    created_at: str = field(default_factory=lambda: datetime.now(UTC).isoformat())
    updated_at: str = field(default_factory=lambda: datetime.now(UTC).isoformat())


class MemoryManager:
    """مدیریت تاریخچه‌های چت با ذخیره‌سازی محلی JSON."""

    def __init__(
        self,
        state_dir: str = ".state",
        max_turns: int = 15,
        max_saved_sessions: int = 5000,
        default_persona: str = "general",
    ):
        self.state_dir = Path(state_dir)
        self.file_path = self.state_dir / "chat_memory.json"
        self.max_turns = max_turns
        self.max_saved_sessions = max_saved_sessions
        if default_persona in PERSONAS:
            self.default_persona = default_persona
        else:
            log.warning(
                "شخصیت پیش‌فرض «%s» وجود ندارد؛ از «general» استفاده می‌شود.", default_persona
            )
            self.default_persona = "general"
        self._lock = threading.Lock()
        self._sessions: dict[int, ChatSession] = {}
        self._load()

    def _new_session(self, chat_id: int) -> ChatSession:
        return ChatSession(chat_id=chat_id, persona_id=self.default_persona)

    def _load(self) -> None:
        if not self.file_path.exists():
            return
        try:
            with open(self.file_path, encoding="utf-8") as f:
                raw_data = json.load(f)
        except Exception as exc:
            log.warning("بارگذاری حافظه گفتگوها با خطا مواجه شد: %s", exc)
            return
        if not isinstance(raw_data, dict):
            log.warning("ساختار فایل حافظه نامعتبر است؛ از تاریخچه خالی استفاده می‌شود.")
            return

        restored = 0
        for chat_id_str, sess_data in raw_data.items():
            try:
                chat_id = int(chat_id_str)
                msgs = [
                    ChatMessage(
                        role=m.get("role", "user"),
                        content=m.get("content", ""),
                        timestamp=m.get("timestamp", ""),
                    )
                    for m in sess_data.get("messages", [])
                ]
                raw_facts = sess_data.get("facts") or []
                facts = (
                    [f for f in raw_facts if isinstance(f, str) and f.strip()]
                    if isinstance(raw_facts, list)
                    else []
                )
                self._sessions[chat_id] = ChatSession(
                    chat_id=chat_id,
                    # شخصیت طنز قدیمی («joker» و...) به «general» جدی برمی‌گردد
                    persona_id=get_persona(sess_data.get("persona_id")).id,
                    custom_system_prompt=sess_data.get("custom_system_prompt"),
                    model_override=sess_data.get("model_override"),
                    messages=msgs,
                    facts=facts,
                    created_at=sess_data.get("created_at", ""),
                    updated_at=sess_data.get("updated_at", ""),
                )
                restored += 1
            except Exception as exc:
                log.warning("بازیابی جلسه «%s» ممکن نبود و نادیده گرفته شد: %s", chat_id_str, exc)
        log.info("تعداد %d جلسه چت از دیسک بازیابی شد.", restored)

    def _touch(self, session: ChatSession) -> None:
        session.updated_at = datetime.now(UTC).isoformat()

    def _evict_old_sessions(self) -> None:
        if self.max_saved_sessions <= 0:
            return
        if len(self._sessions) <= self.max_saved_sessions:
            return
        ordered = sorted(
            self._sessions.values(),
            key=lambda s: s.updated_at or s.created_at,
            reverse=True,
        )
        keep = {session.chat_id for session in ordered[: self.max_saved_sessions]}
        removed = [cid for cid in self._sessions if cid not in keep]
        for cid in removed:
            del self._sessions[cid]
        log.info(
            "سقف %d نشست حافظه پر شد؛ %d نشست قدیمی حذف شد.",
            self.max_saved_sessions,
            len(removed),
        )

    def _save(self) -> None:
        try:
            self.state_dir.mkdir(parents=True, exist_ok=True)
            self._evict_old_sessions()
            export_data = {}
            for chat_id, sess in self._sessions.items():
                export_data[str(chat_id)] = {
                    "chat_id": sess.chat_id,
                    "persona_id": sess.persona_id,
                    "custom_system_prompt": sess.custom_system_prompt,
                    "model_override": sess.model_override,
                    "facts": sess.facts,
                    "created_at": sess.created_at,
                    "updated_at": sess.updated_at,
                    "messages": [
                        {"role": m.role, "content": m.content, "timestamp": m.timestamp}
                        for m in sess.messages[-(self.max_turns * 2) :]
                    ],
                }
            temp_file = self.file_path.with_suffix(".tmp")
            with open(temp_file, "w", encoding="utf-8") as f:
                json.dump(export_data, f, ensure_ascii=False, indent=2)
            temp_file.replace(self.file_path)
        except Exception as exc:
            log.warning("ذخیره حافظه روی دیسک با خطا مواجه شد: %s", exc)

    # --- نشست و پیام‌ها ---

    def get_or_create_session(self, chat_id: int) -> ChatSession:
        with self._lock:
            if chat_id not in self._sessions:
                self._sessions[chat_id] = self._new_session(chat_id)
            return self._sessions[chat_id]

    def _prune(self, session: ChatSession) -> None:
        max_msgs = self.max_turns * 2
        if len(session.messages) > max_msgs:
            session.messages = session.messages[-max_msgs:]

    def add_user_message(self, chat_id: int, content: str) -> None:
        with self._lock:
            session = self._sessions.setdefault(chat_id, self._new_session(chat_id))
            session.messages.append(ChatMessage(role="user", content=content))
            self._touch(session)
            self._prune(session)
            self._save()

    def add_assistant_message(self, chat_id: int, content: str) -> None:
        with self._lock:
            session = self._sessions.setdefault(chat_id, self._new_session(chat_id))
            session.messages.append(ChatMessage(role="assistant", content=content))
            self._touch(session)
            self._prune(session)
            self._save()

    def clear(self, chat_id: int) -> None:
        with self._lock:
            if chat_id in self._sessions:
                self._sessions[chat_id].messages.clear()
                self._touch(self._sessions[chat_id])
                self._save()

    def remove_last_turn(self, chat_id: int) -> int:
        """حذف آخرین نوبت (پاسخ دستیار + پیام کاربر)؛ تعداد حذف‌شده."""
        with self._lock:
            session = self._sessions.get(chat_id)
            if not session or not session.messages:
                return 0
            removed = 0
            if session.messages[-1].role == "assistant":
                session.messages.pop()
                removed += 1
            if session.messages and session.messages[-1].role == "user":
                session.messages.pop()
                removed += 1
            if removed:
                self._touch(session)
                self._save()
            return removed

    def pop_last_user_message(self, chat_id: int) -> bool:
        """واگرد پیام کاربر بی‌پاسخ (برای نوبت ناموفق مدل)."""
        with self._lock:
            session = self._sessions.get(chat_id)
            if not session or not session.messages:
                return False
            if session.messages[-1].role != "user":
                return False
            session.messages.pop()
            self._touch(session)
            self._save()
            return True

    # --- شخصیت و مدل ---

    def set_persona(self, chat_id: int, persona_id: str) -> str:
        """تنظیم شخصیت؛ شناسهٔ معتبر نهایی (پس از اعتبارسنجی به فهرست جدی) برمی‌گردد."""
        valid_id = get_persona(persona_id).id
        with self._lock:
            session = self._sessions.setdefault(chat_id, self._new_session(chat_id))
            session.persona_id = valid_id
            session.custom_system_prompt = None
            self._touch(session)
            self._save()
            return valid_id

    def set_custom_prompt(self, chat_id: int, prompt: str) -> None:
        with self._lock:
            session = self._sessions.setdefault(chat_id, self._new_session(chat_id))
            session.custom_system_prompt = prompt
            self._touch(session)
            self._save()

    def set_model(self, chat_id: int, model_name: str | None) -> None:
        with self._lock:
            session = self._sessions.setdefault(chat_id, self._new_session(chat_id))
            session.model_override = model_name
            self._touch(session)
            self._save()

    def get_model(self, chat_id: int, default_model: str) -> str:
        with self._lock:
            session = self._sessions.get(chat_id)
            if session and session.model_override:
                return session.model_override
            return default_model

    def get_messages_for_llm(self, chat_id: int) -> list[dict]:
        """آرایهٔ پیام‌ها برای مدل: پرامپت سیستمی جدی + قواعد ثابت + واقعیت‌ها + تاریخچه."""
        with self._lock:
            session = self._sessions.setdefault(chat_id, self._new_session(chat_id))
            if session.custom_system_prompt:
                system_text = session.custom_system_prompt
            else:
                system_text = get_persona(session.persona_id).system_prompt

            # قواعد پایهٔ نسخهٔ جدی همیشه (حتی برای پرامپت سفارشی) پایبند است.
            system_text += f"\n\n{SERIOUS_BASE_RULES}"

            if session.facts:
                system_text += (
                    "\n\nاطلاعات ماندگاری که کاربر دربارهٔ خود ذخیره کرده است؛ "
                    "همیشه در پاسخ‌ها به آن‌ها احترام بگذار:\n"
                    + "\n".join(f"- {fact}" for fact in session.facts)
                )

            formatted: list[dict] = [{"role": "system", "content": system_text}]
            for msg in session.messages:
                formatted.append({"role": msg.role, "content": msg.content})
            return formatted

    def get_history(self, chat_id: int) -> list[ChatMessage]:
        with self._lock:
            session = self._sessions.get(chat_id)
            return list(session.messages) if session else []

    # --- واقعیت‌های ماندگار (/remember) ---

    def add_fact(self, chat_id: int, fact: str) -> str:
        """ذخیرهٔ یک واقعیت ماندگار؛ وضعیت: added | duplicate | full"""
        fact = fact.strip()
        with self._lock:
            session = self._sessions.setdefault(chat_id, self._new_session(chat_id))
            if fact in session.facts:
                return "duplicate"
            if len(session.facts) >= MAX_FACTS_PER_SESSION:
                return "full"
            session.facts.append(fact)
            self._touch(session)
            self._save()
            return "added"

    def forget_fact(self, chat_id: int, key: str) -> str | None:
        """حذف واقعیت با شمارهٔ (۱-based) یا تطبیق دقیق متن؛ متن حذف‌شده یا None."""
        key = key.strip()
        with self._lock:
            session = self._sessions.get(chat_id)
            if not session or not session.facts:
                return None
            target: str | None = None
            if key.isdigit():
                index = int(key)
                if 1 <= index <= len(session.facts):
                    target = session.facts[index - 1]
            if target is None and key in session.facts:
                target = key
            if target is None:
                return None
            session.facts.remove(target)
            self._touch(session)
            self._save()
            return target

    def get_facts(self, chat_id: int) -> list[str]:
        with self._lock:
            session = self._sessions.get(chat_id)
            return list(session.facts) if session else []

    def get_stats(self, chat_id: int) -> dict:
        with self._lock:
            session = self._sessions.get(chat_id)
            if not session:
                return {
                    "turns": 0,
                    "messages_count": 0,
                    "persona_id": self.default_persona,
                    "model_override": None,
                    "has_custom_prompt": False,
                    "facts_count": 0,
                }
            return {
                "turns": sum(1 for m in session.messages if m.role == "user"),
                "messages_count": len(session.messages),
                "persona_id": get_persona(session.persona_id).id,
                "model_override": session.model_override,
                "has_custom_prompt": bool(session.custom_system_prompt),
                "facts_count": len(session.facts),
            }
