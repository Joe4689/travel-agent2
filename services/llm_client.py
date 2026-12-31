from __future__ import annotations

import time
from typing import Any

import httpx

from core.config import Settings
from core.exceptions import LLMClientError
from core.metrics import LLM_CALLS, LLM_SECONDS, LLM_TOKENS, llm_task


def _ollama_error(exc: Exception) -> str:
    """Ollama's own explanation, such as "model 'x' not found", or "" if it sent none."""
    if not isinstance(exc, httpx.HTTPStatusError):
        return ""
    try:
        body = exc.response.json()
    except ValueError:
        return ""
    error = body.get("error") if isinstance(body, dict) else None
    return error if isinstance(error, str) else ""


class OllamaClient:
    """Small transport-only client for Ollama; prompts and agent logic stay elsewhere."""

    def __init__(self, settings: Settings, client: httpx.AsyncClient | None = None) -> None:
        self.base_url = settings.ollama_base_url.rstrip("/")
        self.model = settings.ollama_model
        self.temperature = settings.ollama_temperature
        self.seed = settings.ollama_seed
        self.num_ctx = settings.ollama_num_ctx
        self.timeout = settings.ollama_timeout
        self._client = client

    async def chat_structured(
        self,
        messages: list[dict[str, str]],
        schema: dict[str, Any],
        max_tokens: int | None = None,
        free_order: bool = False,
    ) -> str:
        task, start, result = llm_task(schema), time.perf_counter(), "error"
        try:
            answer = await self._chat(messages, schema, max_tokens, free_order)
            result = "ok"
            return answer
        except LLMClientError as exc:
            if isinstance(exc.__cause__, httpx.TimeoutException):
                result = "timeout"
            raise
        finally:
            LLM_CALLS.labels(task, result).inc()
            LLM_SECONDS.labels(task).observe(time.perf_counter() - start)

    async def _chat(
        self, messages: list[dict[str, str]], schema: dict[str, Any], max_tokens: int | None, free_order: bool
    ) -> str:
        payload: dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            # a schema makes Ollama write the keys in the schema's order, so a model that
            # writes facts in the user's order can skip some; "json" only asks for valid JSON
            "format": "json" if free_order else schema,
            "stream": False,
            "think": False,
            "options": {
                "temperature": self.temperature,
                "seed": self.seed,
                "num_ctx": self.num_ctx,
            },
        }
        if max_tokens:
            payload["options"]["num_predict"] = max_tokens
        try:
            if self._client is not None:
                response = await self._client.post(
                    f"{self.base_url}/api/chat", json=payload, timeout=self.timeout
                )
                response.raise_for_status()
                data = response.json()
            else:
                async with httpx.AsyncClient(timeout=self.timeout) as client:
                    response = await client.post(f"{self.base_url}/api/chat", json=payload)
                    response.raise_for_status()
                    data = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            # timeouts have an empty message, so add the type; a missing model is a 404,
            # which looks like a wrong URL without Ollama's explanation. That goes first,
            # because httpx's own text runs over two lines
            reason = _ollama_error(exc)
            raise LLMClientError(
                "Unable to get structured chat output: "
                + (f"Ollama says: {reason}. " if reason else "")
                + f"{type(exc).__name__}: {exc}"
            ) from exc
        message = data.get("message") if isinstance(data, dict) else None
        content = message.get("content") if isinstance(message, dict) else None
        if not isinstance(content, str):
            raise LLMClientError("Ollama returned an invalid chat payload.")
        for kind, name in (("read", "prompt_eval_count"), ("written", "eval_count")):
            if isinstance(data.get(name), int):
                LLM_TOKENS.labels(kind).inc(data[name])
        return content
