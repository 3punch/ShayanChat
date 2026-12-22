"""تست موتور جریانی مدل (Ollama NDJSON و OpenAI SSE) بدون شبکه."""

import json

import pytest

import src.llm as llm
from src.llm import (
    LLMError,
    extract_thinking,
    iter_ollama_deltas,
    iter_openai_sse_deltas,
    stream_generate,
    strip_thinking_partial,
)


async def as_lines(items):
    for item in items:
        yield item


def test_extract_thinking():
    thinking, answer = extract_thinking("<think>فکر</think>پاسخ نهایی")
    assert thinking == "فکر"
    assert answer == "پاسخ نهایی"


def test_strip_partial_thinking():
    assert strip_thinking_partial("<think>ناتمام") == ""
    assert strip_thinking_partial("پاسخ") == "پاسخ"


@pytest.mark.asyncio
async def test_iter_ollama_deltas_with_thinking_field():
    lines = [
        json.dumps({"message": {"thinking": "در حال فکر", "content": ""}, "done": False}),
        json.dumps({"message": {"thinking": "", "content": "سلام"}, "done": False}),
        json.dumps({"message": {"thinking": "", "content": " دنیا"}, "done": True,
                    "done_reason": "stop", "eval_count": 5, "eval_duration": 100}),
    ]
    meta: dict = {}
    chunks = [c async for c in iter_ollama_deltas(as_lines(lines), meta)]
    joined = "".join(chunks)
    assert strip_thinking_partial(joined) == "سلام دنیا"
    assert meta["eval_count"] == 5
    assert meta["done_reason"] == "stop"


@pytest.mark.asyncio
async def test_iter_openai_sse_deltas():
    payloads = [
        {"choices": [{"delta": {"reasoning_content": "فکر"}}]},
        {"choices": [{"delta": {"content": "پاسخ"}}]},
        {"choices": [{"delta": {"content": " دوم"}}], "usage": {"completion_tokens": 3}},
    ]
    lines = [f"data: {json.dumps(p, ensure_ascii=False)}" for p in payloads] + ["data: [DONE]"]
    meta: dict = {}
    chunks = [c async for c in iter_openai_sse_deltas(as_lines(lines), meta)]
    assert strip_thinking_partial("".join(chunks)) == "پاسخ دوم"
    assert meta["eval_count"] == 3


@pytest.mark.asyncio
async def test_stream_generate_ollama(monkeypatch):
    async def fake_ollama(*args, **kwargs):
        yield "سلام"
        yield " دنیا"

    monkeypatch.setattr(llm, "_stream_ollama", fake_ollama)
    out = [c async for c in stream_generate(host="http://x", model="m", messages=[])]
    assert "".join(out) == "سلام دنیا"


@pytest.mark.asyncio
async def test_stream_generate_retries_when_only_thinking_was_returned(monkeypatch):
    calls = []

    async def fake_ollama(*args, **kwargs):
        calls.append(kwargs["messages"])
        if len(calls) == 1:
            yield "<think>استدلال داخلی</think>"
        else:
            yield "پاسخ نهایی"

    monkeypatch.setattr(llm, "_stream_ollama", fake_ollama)
    messages = [
        {"role": "system", "content": "دستیار باش"},
        {"role": "user", "content": "سلام"},
    ]

    out = [c async for c in stream_generate(host="http://x", model="m", messages=messages)]

    assert len(calls) == 2
    assert "پاسخ نهاییِ قابل نمایش نداشت" in calls[1][-1]["content"]
    assert llm.extract_thinking("".join(out))[1] == "پاسخ نهایی"


@pytest.mark.asyncio
async def test_stream_generate_falls_back_to_ollama(monkeypatch):
    async def failing_api(*args, **kwargs):
        raise LLMError("api down")
        yield  # unreachable; async generator marker

    async def fake_ollama(*args, **kwargs):
        yield "از اولاما"

    monkeypatch.setattr(llm, "_stream_api", failing_api)
    monkeypatch.setattr(llm, "_stream_ollama", fake_ollama)
    out = [
        c
        async for c in stream_generate(
            host="http://x", model="m", messages=[], api_key="k", api_base_url="http://a"
        )
    ]
    assert "".join(out) == "از اولاما"
