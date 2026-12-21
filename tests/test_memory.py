"""تست حافظهٔ ماندگار نسخهٔ جدی."""

import json

from src.memory import MemoryManager
from src.personas import SERIOUS_BASE_RULES


def make_memory(tmp_path, **kwargs) -> MemoryManager:
    return MemoryManager(state_dir=str(tmp_path), **kwargs)


def test_add_messages_and_prune(tmp_path):
    memory = make_memory(tmp_path, max_turns=2)
    for index in range(3):
        memory.add_user_message(1, f"پرسش {index}")
        memory.add_assistant_message(1, f"پاسخ {index}")
    history = memory.get_history(1)
    assert len(history) == 4  # پنجرهٔ لغزان: حداکثر max_turns*2 پیام
    assert history[-1].content == "پاسخ 2"


def test_persistence_roundtrip(tmp_path):
    memory = make_memory(tmp_path)
    memory.add_user_message(7, "سلام")
    memory.set_persona(7, "coder")
    assert memory.add_fact(7, "نام من شایان است") == "added"

    reloaded = make_memory(tmp_path)
    assert reloaded.get_or_create_session(7).persona_id == "coder"
    assert reloaded.get_facts(7) == ["نام من شایان است"]


def test_old_humorous_persona_falls_back_on_load(tmp_path):
    state = tmp_path
    state.mkdir(parents=True, exist_ok=True)
    data = {
        "42": {
            "chat_id": 42,
            "persona_id": "joker",
            "custom_system_prompt": None,
            "model_override": None,
            "facts": [],
            "mood_id": "poetic",
            "summary": "خلاصه قدیمی",
            "messages": [{"role": "user", "content": "سلام", "timestamp": ""}],
        }
    }
    (state / "chat_memory.json").write_text(
        json.dumps(data, ensure_ascii=False), encoding="utf-8"
    )
    memory = make_memory(tmp_path)
    assert memory.get_or_create_session(42).persona_id == "general"


def test_set_persona_validates(tmp_path):
    memory = make_memory(tmp_path)
    assert memory.set_persona(1, "pirate") == "general"
    assert memory.set_persona(1, "academic") == "academic"


def test_system_prompt_always_includes_serious_rules(tmp_path):
    memory = make_memory(tmp_path)
    memory.add_user_message(1, "سلام")
    system = memory.get_messages_for_llm(1)[0]["content"]
    assert SERIOUS_BASE_RULES in system

    memory.set_custom_prompt(1, "تو یک دستیار سفارشی هستی.")
    system = memory.get_messages_for_llm(1)[0]["content"]
    assert "دستیار سفارشی" in system
    assert SERIOUS_BASE_RULES in system  # حتی پرامپت سفارشی هم جدی می‌ماند


def test_facts_duplicate_full_and_forget(tmp_path):
    memory = make_memory(tmp_path)
    assert memory.add_fact(1, "نکته یک") == "added"
    assert memory.add_fact(1, "نکته یک") == "duplicate"
    assert memory.forget_fact(1, "1") == "نکته یک"
    assert memory.forget_fact(1, "1") is None


def test_remove_last_turn_and_pop(tmp_path):
    memory = make_memory(tmp_path)
    memory.add_user_message(1, "پرسش")
    memory.add_assistant_message(1, "پاسخ")
    assert memory.remove_last_turn(1) == 2
    assert memory.get_history(1) == []

    memory.add_user_message(1, "پرسش بی‌پاسخ")
    assert memory.pop_last_user_message(1) is True
    assert memory.get_history(1) == []
