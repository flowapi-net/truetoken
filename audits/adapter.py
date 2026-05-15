import json
import time
from dataclasses import dataclass, field
from threading import local
from urllib.parse import urljoin

import httpx


class ProviderError(Exception):
    pass


@dataclass
class AdapterResponse:
    response_text: str = ""
    model_returned: str = ""
    usage: dict = field(default_factory=dict)
    finish_reason: str = ""
    ttft_ms: int | None = None
    tokens_per_second: float | None = None
    inter_token_times_ms: list[int] = field(default_factory=list)
    raw_response: dict = field(default_factory=dict)


class OpenAIChatAdapter:
    def __init__(self, base_url, api_key, timeout=60):
        self.base_url = base_url.rstrip("/") + "/"
        self.api_key = api_key
        self.timeout = timeout
        self._thread_local = local()

    def chat_completion(self, model, prompt, params):
        if params.get("stream"):
            return self._streaming_completion(model, prompt, params)
        return self._non_streaming_completion(model, prompt, params)

    def list_models(self):
        url = urljoin(self.base_url, "models")
        try:
            response = httpx.get(url, headers=self._headers(), timeout=min(self.timeout, 20))
            response.raise_for_status()
            payload = response.json()
        except httpx.HTTPError as exc:
            raise ProviderError(str(exc)) from exc
        except ValueError as exc:
            raise ProviderError("Provider returned non-JSON response") from exc

        data = payload.get("data")
        if not isinstance(data, list):
            raise ProviderError("Provider response did not include a models data list")
        model_ids = []
        for item in data:
            if isinstance(item, dict) and item.get("id"):
                model_ids.append(str(item["id"]))
            elif isinstance(item, str):
                model_ids.append(item)
        return sorted(set(model_ids))

    def _payload(self, model, prompt, params):
        return {
            "model": model,
            "messages": [
                {"role": "system", "content": params["system_prompt"]},
                {"role": "user", "content": prompt},
            ],
            "temperature": params["temperature"],
            "top_p": params["top_p"],
            "max_tokens": params["max_tokens"],
            "stream": params["stream"],
        }

    def _headers(self):
        return {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }

    def _non_streaming_completion(self, model, prompt, params):
        started = time.perf_counter()
        url = urljoin(self.base_url, "chat/completions")
        try:
            response = self._client().post(url, json=self._payload(model, prompt, params))
            elapsed = time.perf_counter() - started
            response.raise_for_status()
            payload = response.json()
        except httpx.HTTPError as exc:
            raise ProviderError(str(exc)) from exc
        except ValueError as exc:
            raise ProviderError("Provider returned non-JSON response") from exc

        choices = payload.get("choices") or []
        if not choices:
            raise ProviderError("Provider response did not include choices")
        message = choices[0].get("message") or {}
        text = message.get("content") or ""
        usage = payload.get("usage") or {}
        completion_tokens = usage.get("completion_tokens") or 0
        tokens_per_second = completion_tokens / elapsed if elapsed and completion_tokens else None
        return AdapterResponse(
            response_text=text,
            model_returned=payload.get("model") or "",
            usage=usage,
            finish_reason=choices[0].get("finish_reason") or "",
            ttft_ms=int(elapsed * 1000),
            tokens_per_second=tokens_per_second,
            raw_response=payload,
        )

    def _streaming_completion(self, model, prompt, params):
        started = time.perf_counter()
        first_token_at = None
        chunks = []
        raw_events = []
        url = urljoin(self.base_url, "chat/completions")
        try:
            with httpx.stream(
                "POST",
                url,
                headers=self._headers(),
                json=self._payload(model, prompt, params),
                timeout=self.timeout,
            ) as response:
                response.raise_for_status()
                for line in response.iter_lines():
                    if not line or not line.startswith("data: "):
                        continue
                    data = line[6:]
                    if data == "[DONE]":
                        break
                    event = json.loads(data)
                    raw_events.append(event)
                    choices = event.get("choices") or []
                    if not choices:
                        continue
                    delta = choices[0].get("delta") or {}
                    content = delta.get("content")
                    if content:
                        if first_token_at is None:
                            first_token_at = time.perf_counter()
                        chunks.append(content)
        except httpx.HTTPError as exc:
            raise ProviderError(str(exc)) from exc
        except ValueError as exc:
            raise ProviderError("Provider returned malformed stream event") from exc

        elapsed = time.perf_counter() - started
        text = "".join(chunks)
        ttft_ms = int((first_token_at - started) * 1000) if first_token_at else None
        return AdapterResponse(
            response_text=text,
            ttft_ms=ttft_ms,
            tokens_per_second=(len(text.split()) / elapsed) if elapsed and text else None,
            raw_response={"streaming_events": raw_events},
        )

    def _client(self):
        client = getattr(self._thread_local, "client", None)
        if client is None:
            client = httpx.Client(headers=self._headers(), timeout=self.timeout, trust_env=True)
            self._thread_local.client = client
        return client
