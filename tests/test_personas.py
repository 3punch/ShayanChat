"""تست شخصیت‌های نسخهٔ جدی: هیچ اثری از طنز IRCbot نباید باقی مانده باشد."""

from src.personas import PERSONAS, SERIOUS_BASE_RULES, get_persona, list_personas

HUMOROUS_IDS = {"joker", "pirate", "gamer", "hype", "creative"}


def test_only_serious_personas_exist():
    assert set(PERSONAS) == {"general", "coder", "academic", "concise"}
    assert HUMOROUS_IDS.isdisjoint(PERSONAS)


def test_humorous_ids_fall_back_to_general():
    for persona_id in HUMOROUS_IDS | {"joker", "unknown-xyz", "", None}:
        assert get_persona(persona_id).id == "general"


def test_serious_rules_forbid_humor():
    assert "شوخی" in SERIOUS_BASE_RULES
    assert "کنایه" in SERIOUS_BASE_RULES
    assert "رُست" in SERIOUS_BASE_RULES
    assert "ایموجی" in SERIOUS_BASE_RULES


def test_persona_prompts_have_no_humor_instructions():
    for persona in list_personas():
        assert "🤡" not in persona.system_prompt
        assert "😂" not in persona.system_prompt
        assert "رُست کردن" not in persona.system_prompt
        assert "کل‌کل" not in persona.system_prompt


def test_general_is_default():
    assert get_persona("general").name == "دستیار هوشمند"
