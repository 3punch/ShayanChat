"""تست کنترل دسترسی."""

from src.access import AccessPolicy, parse_ids


def test_parse_ids():
    assert parse_ids("123, 456;789  0") == frozenset({123, 456, 789, 0})
    assert parse_ids("") == frozenset()
    assert parse_ids("@username, abc") == frozenset()


def test_open_when_no_allowlist():
    policy = AccessPolicy()
    assert policy.is_allowed(1, 2) is True
    assert policy.restricted is False


def test_restricted_policy():
    policy = AccessPolicy(allowed_user_ids=frozenset({10}), allowed_chat_ids=frozenset({-5}))
    assert policy.is_allowed(10, 999) is True
    assert policy.is_allowed(11, -5) is True
    assert policy.is_allowed(11, 999) is False
    assert policy.is_allowed(None, None) is False


def test_owner_fallback_to_allowlist():
    class FakeSettings:
        allowed_user_ids = "10, 20"
        allowed_chat_ids = ""
        owner_user_ids = ""

    policy = AccessPolicy.from_settings(FakeSettings())
    assert policy.is_owner(10) is True
    assert policy.is_owner(20) is True
    assert policy.is_owner(30) is False


def test_explicit_owners():
    class FakeSettings:
        allowed_user_ids = "10"
        allowed_chat_ids = ""
        owner_user_ids = "99"

    policy = AccessPolicy.from_settings(FakeSettings())
    assert policy.is_owner(99) is True
    assert policy.is_owner(10) is False
