import json
from pathlib import Path

import httpx
import pytest

from legalrag.config import Settings
from legalrag.generation.llm import LLMError, OpenAICompatLLM, RateLimiter

Q = [{"role": "user", "content": "q"}]


def transport(handler):
    return httpx.Client(transport=httpx.MockTransport(handler))


def test_complete_sends_openai_payload_and_returns_text():
    seen = {}

    def handler(req):
        seen.update(json.loads(req.content))
        seen["auth"] = req.headers.get("authorization")
        seen["url"] = str(req.url)
        return httpx.Response(200, json={"choices": [{"message": {"content": "hi"}}]})

    llm = OpenAICompatLLM("https://x/v1", "k", RateLimiter(100, 10**6), transport(handler))
    out = llm.complete(Q, model="m", max_tokens=5, json_mode=True)
    assert out == "hi" and seen["model"] == "m"
    assert seen["response_format"] == {"type": "json_object"}
    assert seen["auth"] == "Bearer k" and seen["url"] == "https://x/v1/chat/completions"


def test_no_auth_header_without_key():
    seen = {}

    def handler(req):
        seen["auth"] = req.headers.get("authorization")
        return httpx.Response(200, json={"choices": [{"message": {"content": "x"}}]})

    OpenAICompatLLM(
        "http://localhost:11434/v1", "", RateLimiter(100, 10**6), transport(handler)
    ).complete(Q, model="m", max_tokens=5)
    assert seen["auth"] is None


def test_stream_parses_sse_chunks():
    body = "".join(
        f"data: {json.dumps({'choices': [{'delta': {'content': t}}]})}\n\n"
        for t in ["Yes", ", 60", " days"]
    )
    body += 'data: {"choices":[{"delta":{}}]}\n\ndata: [DONE]\n\n'
    llm = OpenAICompatLLM(
        "https://x/v1",
        "",
        RateLimiter(100, 10**6),
        transport(lambda r: httpx.Response(200, text=body)),
    )
    assert "".join(llm.stream(Q, model="m", max_tokens=5)) == "Yes, 60 days"


def test_retries_429_then_succeeds_honouring_retry_after():
    calls, slept = [], []

    def handler(req):
        calls.append(1)
        if len(calls) == 1:
            return httpx.Response(429, headers={"retry-after": "3"})
        return httpx.Response(200, json={"choices": [{"message": {"content": "ok"}}]})

    llm = OpenAICompatLLM(
        "https://x/v1", "k", RateLimiter(100, 10**6), transport(handler), sleep=slept.append
    )
    assert llm.complete(Q, model="m", max_tokens=5) == "ok"
    assert len(calls) == 2 and slept[0] >= 3


def test_gives_up_after_three_attempts_with_rate_limited_error():
    calls = []
    llm = OpenAICompatLLM(
        "https://x/v1",
        "k",
        RateLimiter(100, 10**6),
        transport(lambda r: calls.append(1) or httpx.Response(429)),
        sleep=lambda s: None,
    )
    with pytest.raises(LLMError) as e:
        llm.complete(Q, model="m", max_tokens=5)
    assert e.value.code == "rate_limited" and len(calls) == 3


def test_400_is_provider_error_without_retry():
    calls = []
    llm = OpenAICompatLLM(
        "https://x/v1",
        "k",
        RateLimiter(100, 10**6),
        transport(lambda r: calls.append(1) or httpx.Response(400, text="bad model")),
        sleep=lambda s: None,
    )
    with pytest.raises(LLMError) as e:
        llm.complete(Q, model="m", max_tokens=5)
    assert e.value.code == "provider_error" and "400" in e.value.message and calls == [1]


def test_unreadable_body_is_bad_response():
    llm = OpenAICompatLLM(
        "https://x/v1",
        "k",
        RateLimiter(100, 10**6),
        transport(lambda r: httpx.Response(200, text="<html>")),
        sleep=lambda s: None,
    )
    with pytest.raises(LLMError) as e:
        llm.complete(Q, model="m", max_tokens=5)
    assert e.value.code == "bad_response"


def test_timeout_maps_to_timeout():
    def handler(req):
        raise httpx.ReadTimeout("slow")

    llm = OpenAICompatLLM(
        "https://x/v1", "k", RateLimiter(100, 10**6), transport(handler), sleep=lambda s: None
    )
    with pytest.raises(LLMError) as e:
        llm.complete(Q, model="m", max_tokens=5)
    assert e.value.code == "timeout"


def test_rate_limiter_waits_for_token_budget():
    now = [0.0]
    slept = []

    def sleep(s):
        slept.append(s)
        now[0] += s

    rl = RateLimiter(rpm=100, tpm=1000, clock=lambda: now[0], sleep=sleep)
    rl.acquire(800)
    rl.acquire(100)
    assert slept == []
    rl.acquire(500)
    assert sum(slept) == pytest.approx(60.0, abs=0.01)


def test_settings_accept_groq_api_key_alias(monkeypatch):
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    monkeypatch.setenv("GROQ_API_KEY", "g")
    s = Settings()
    assert s.llm_api_key == "g" and s.answer_model == "openai/gpt-oss-120b"
    assert not s.llm_is_local
    assert Settings(llm_base_url="http://localhost:11434/v1").llm_is_local


def test_long_retry_after_fails_fast():
    calls, slept = [], []
    llm = OpenAICompatLLM(
        "https://x/v1",
        "k",
        RateLimiter(100, 10**6),
        transport(
            lambda r: calls.append(1) or httpx.Response(429, headers={"retry-after": "3600"})
        ),
        sleep=slept.append,
    )
    with pytest.raises(LLMError) as e:
        llm.complete(Q, model="m", max_tokens=5)
    assert e.value.code == "rate_limited" and calls == [1] and slept == []
    assert "60 minutes" in e.value.message


def test_rate_limiter_is_thread_safe():
    import threading

    rl = RateLimiter(rpm=10**6, tpm=10**9)
    errors = []

    def worker():
        try:
            for _ in range(300):
                rl.acquire(1)
        except Exception as exc:  # noqa: BLE001
            errors.append(exc)

    threads = [threading.Thread(target=worker) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert errors == []


def test_rate_limiter_keeps_separate_windows_per_key():
    now = [0.0]
    slept = []
    rl = RateLimiter(rpm=100, tpm=1000, clock=lambda: now[0], sleep=slept.append)
    rl.acquire(900, key="big-model")
    rl.acquire(900, key="small-model")
    assert slept == []


def _stream_llm(body):
    return OpenAICompatLLM(
        "https://x/v1",
        "",
        RateLimiter(100, 10**6),
        transport(lambda r: httpx.Response(200, text=body)),
    )


def test_stream_skips_empty_choices_and_null_delta():
    body = (
        'data: {"choices": []}\n\n'
        'data: {"choices": [{"delta": null}]}\n\n'
        'data: {"choices": [{"delta": {"content": "ok"}, "finish_reason": "stop"}]}\n\n'
        "data: [DONE]\n\n"
    )
    assert "".join(_stream_llm(body).stream(Q, model="m", max_tokens=5)) == "ok"


def test_stream_ending_without_done_is_bad_response():
    body = 'data: {"choices": [{"delta": {"content": "half an ans"}}]}\n\n'
    with pytest.raises(LLMError) as e:
        "".join(_stream_llm(body).stream(Q, model="m", max_tokens=5))
    assert e.value.code == "bad_response"


def test_stream_error_chunk_is_provider_error():
    body = 'data: {"error": {"message": "model overloaded"}}\n\n'
    with pytest.raises(LLMError) as e:
        "".join(_stream_llm(body).stream(Q, model="m", max_tokens=5))
    assert e.value.code == "provider_error" and "model overloaded" in e.value.message


def test_complete_non_string_content_is_bad_response():
    llm = OpenAICompatLLM(
        "https://x/v1",
        "k",
        RateLimiter(100, 10**6),
        transport(
            lambda r: httpx.Response(200, json={"choices": [{"message": {"content": ["x"]}}]})
        ),
    )
    with pytest.raises(LLMError) as e:
        llm.complete(Q, model="m", max_tokens=5)
    assert e.value.code == "bad_response"


def test_defaults_are_current_groq_models(monkeypatch):
    for k in (
        "ANSWER_MODEL",
        "UTILITY_MODEL",
        "LLM_TPM",
        "LLM_REASONING_EFFORT",
        "MAX_ANSWER_TOKENS",
    ):
        monkeypatch.delenv(k, raising=False)
    s = Settings()
    assert (s.answer_model, s.utility_model) == ("openai/gpt-oss-120b", "openai/gpt-oss-20b")
    assert (s.llm_tpm, s.llm_reasoning_effort, s.max_answer_tokens) == (8000, "low", 1500)


def test_reasoning_effort_sent_only_when_set():
    seen = []

    def handler(req):
        seen.append(json.loads(req.content))
        return httpx.Response(200, json={"choices": [{"message": {"content": "x"}}]})

    OpenAICompatLLM(
        "https://x/v1", "k", RateLimiter(100, 10**6), transport(handler), reasoning_effort="low"
    ).complete(Q, model="m", max_tokens=5)
    OpenAICompatLLM("https://x/v1", "k", RateLimiter(100, 10**6), transport(handler)).complete(
        Q, model="m", max_tokens=5
    )
    assert seen[0]["reasoning_effort"] == "low" and "reasoning_effort" not in seen[1]


def test_settings_read_key_from_backend_env_file(tmp_path, monkeypatch):
    from legalrag.config import ENV_FILE

    assert ENV_FILE == Path(__file__).resolve().parents[1] / ".env"
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    env = tmp_path / ".env"
    env.write_text("GROQ_API_KEY=from-file\n", encoding="utf-8")
    monkeypatch.setitem(Settings.model_config, "env_file", env)
    assert Settings().llm_api_key == "from-file"


def test_unit_tests_ignore_the_real_env_file():
    assert Settings.model_config.get("env_file") is None
