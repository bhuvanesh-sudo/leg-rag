"""A small client for any OpenAI-compatible chat API (Groq, Gemini, OpenRouter, Ollama, ...)."""

from __future__ import annotations

import json
import math
import random
import threading
import time
from collections import deque
from collections.abc import Callable, Iterator
from typing import Protocol

import httpx

MAX_ATTEMPTS = 3
MAX_RETRY_AFTER = 20.0  # seconds; a longer wait means a quota is exhausted
RATE_LIMITED = "The LLM provider is rate limiting requests. Wait a minute and try again."
TIMEOUT = "The LLM provider did not respond in time."
BAD_RESPONSE = "The LLM provider sent a response that could not be read."


class LLMError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


class LLM(Protocol):
    def complete(
        self,
        messages: list[dict],
        *,
        model: str,
        max_tokens: int,
        json_mode: bool = False,
        temperature: float = 0.0,
    ) -> str: ...

    def stream(
        self, messages: list[dict], *, model: str, max_tokens: int, temperature: float = 0.1
    ) -> Iterator[str]: ...


def estimate_tokens(text: str) -> int:
    return math.ceil(len(text) / 4)


class RateLimiter:
    """Sliding one-minute window over requests and (estimated) tokens, kept per key (model),
    because providers such as Groq limit each model separately. Safe to share across threads."""

    def __init__(
        self,
        rpm: int,
        tpm: int,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ):
        self.rpm, self.tpm = rpm, tpm
        self.clock, self.sleep = clock, sleep
        self._logs: dict[str, deque[tuple[float, int]]] = {}
        self._lock = threading.Lock()

    def acquire(self, tokens: int, key: str = "default") -> None:
        while True:
            with self._lock:
                log = self._logs.setdefault(key, deque())
                now = self.clock()
                while log and now - log[0][0] >= 60.0:
                    log.popleft()
                used = sum(t for _, t in log)
                if not log or (len(log) < self.rpm and used + tokens <= self.tpm):
                    log.append((now, tokens))
                    return
                wait = max(0.0, 60.0 - (now - log[0][0]))
            self.sleep(wait)


class OpenAICompatLLM:
    def __init__(
        self,
        base_url: str,
        api_key: str,
        limiter: RateLimiter,
        client: httpx.Client | None = None,
        sleep: Callable[[float], None] = time.sleep,
        timeout: float = 60.0,
        reasoning_effort: str = "",
    ):
        self.reasoning_effort = reasoning_effort
        self.url = base_url.rstrip("/") + "/chat/completions"
        self.headers = {"Content-Type": "application/json"}
        if api_key:
            self.headers["Authorization"] = f"Bearer {api_key}"
        self.limiter = limiter
        self.client = client or httpx.Client(timeout=timeout)
        self.sleep = sleep

    # -- helpers -------------------------------------------------------------------------------
    def _budget(self, messages: list[dict], max_tokens: int) -> int:
        return sum(estimate_tokens(m["content"]) for m in messages) + max_tokens

    def _wait(self, attempt: int, response: httpx.Response) -> None:
        delay = float(2**attempt)
        retry_after = response.headers.get("retry-after")
        if retry_after:
            try:
                delay = max(delay, float(retry_after))
            except ValueError:
                pass
        if delay > MAX_RETRY_AFTER:
            minutes = math.ceil(delay / 60)
            raise LLMError(
                "rate_limited",
                f"The LLM provider's usage limit is reached. Try again in about {minutes} minutes.",
            )
        self.sleep(delay + random.uniform(0, 0.5))

    @staticmethod
    def _error_for(response: httpx.Response) -> LLMError:
        if response.status_code == 429:
            return LLMError("rate_limited", RATE_LIMITED)
        body = response.text[:200]
        return LLMError(
            "provider_error", f"The LLM provider returned {response.status_code}: {body}"
        )

    @staticmethod
    def _retryable(response: httpx.Response) -> bool:
        return response.status_code == 429 or response.status_code >= 500

    # -- API -----------------------------------------------------------------------------------
    def complete(
        self,
        messages: list[dict],
        *,
        model: str,
        max_tokens: int,
        json_mode: bool = False,
        temperature: float = 0.0,
    ) -> str:
        payload: dict = {
            "model": model,
            "messages": messages,
            "max_tokens": max_tokens,
            "temperature": temperature,
        }
        if json_mode:
            payload["response_format"] = {"type": "json_object"}
        if self.reasoning_effort:
            payload["reasoning_effort"] = self.reasoning_effort
        for attempt in range(MAX_ATTEMPTS):
            self.limiter.acquire(self._budget(messages, max_tokens), key=model)
            try:
                response = self.client.post(self.url, headers=self.headers, json=payload)
            except httpx.TimeoutException as exc:
                raise LLMError("timeout", TIMEOUT) from exc
            except httpx.HTTPError as exc:
                raise LLMError("provider_error", f"Could not reach the LLM provider: {exc}") from exc
            if response.status_code < 400:
                try:
                    content = response.json()["choices"][0]["message"]["content"]
                except (ValueError, KeyError, IndexError, TypeError) as exc:
                    raise LLMError("bad_response", BAD_RESPONSE) from exc
                if content is None:
                    return ""
                if not isinstance(content, str):
                    raise LLMError("bad_response", BAD_RESPONSE)
                return content
            if self._retryable(response) and attempt < MAX_ATTEMPTS - 1:
                self._wait(attempt, response)
                continue
            raise self._error_for(response)
        raise LLMError("provider_error", "The LLM provider could not be reached.")  # unreachable

    def stream(
        self, messages: list[dict], *, model: str, max_tokens: int, temperature: float = 0.1
    ) -> Iterator[str]:
        payload = {
            "model": model,
            "messages": messages,
            "max_tokens": max_tokens,
            "temperature": temperature,
            "stream": True,
        }
        if self.reasoning_effort:
            payload["reasoning_effort"] = self.reasoning_effort
        for attempt in range(MAX_ATTEMPTS):
            self.limiter.acquire(self._budget(messages, max_tokens), key=model)
            try:
                with self.client.stream("POST", self.url, headers=self.headers, json=payload) as r:
                    if r.status_code >= 400:
                        r.read()
                        if self._retryable(r) and attempt < MAX_ATTEMPTS - 1:
                            self._wait(attempt, r)
                            continue
                        raise self._error_for(r)
                    yield from self._parse_stream(r)
                    return
            except httpx.TimeoutException as exc:
                raise LLMError("timeout", TIMEOUT) from exc
            except httpx.HTTPError as exc:
                raise LLMError("provider_error", f"Could not reach the LLM provider: {exc}") from exc

    @staticmethod
    def _parse_stream(response: httpx.Response) -> Iterator[str]:
        finished = False
        for line in response.iter_lines():
            if not line.startswith("data:"):
                continue
            data = line[5:].strip()
            if data == "[DONE]":
                return
            try:
                chunk = json.loads(data)
            except ValueError as exc:
                raise LLMError("bad_response", BAD_RESPONSE) from exc
            if not isinstance(chunk, dict):
                raise LLMError("bad_response", BAD_RESPONSE)
            if chunk.get("error"):
                err = chunk["error"]
                detail = err.get("message") if isinstance(err, dict) else str(err)
                raise LLMError("provider_error", f"The LLM provider reported an error: {detail}")
            choices = chunk.get("choices") or []
            if not choices or not isinstance(choices[0], dict):
                continue
            if choices[0].get("finish_reason"):
                finished = True
            delta = choices[0].get("delta") or {}
            text = delta.get("content") if isinstance(delta, dict) else None
            if isinstance(text, str) and text:
                yield text
        if not finished:
            raise LLMError("bad_response", "The LLM provider's answer stopped before it finished.")
