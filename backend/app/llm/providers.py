"""Answer-writing models behind one interface.

A provider receives a system prompt and messages and returns text. Nothing else in the
application knows which one is in use. `extractive` is not a model: it tells the assistant to
quote its sources directly.
"""

from __future__ import annotations

import threading
from functools import lru_cache
from typing import Protocol, TypedDict

from app.core.config import get_settings
from app.core.errors import ProviderError
from app.core.logging import get_logger

log = get_logger(__name__)


class ChatMessage(TypedDict):
    role: str
    content: str


class Provider(Protocol):
    name: str
    label: str

    def generate(self, system: str, messages: list[ChatMessage]) -> str: ...


class AnthropicProvider:
    name = "anthropic"

    def __init__(self) -> None:
        import anthropic

        s = get_settings()
        self.model = s.anthropic_model or ""
        self.label = f"Anthropic ({self.model})"
        self._sdk = anthropic
        self._client = anthropic.Anthropic(
            api_key=s.anthropic_api_key.get_secret_value() if s.anthropic_api_key else None,
            timeout=s.llm_timeout_seconds,
        )

    def generate(self, system: str, messages: list[ChatMessage]) -> str:
        try:
            response = self._client.messages.create(
                model=self.model,
                max_tokens=get_settings().llm_max_tokens,
                system=system,
                messages=messages,  # type: ignore[arg-type]
            )
        except self._sdk.RateLimitError as exc:
            raise ProviderError("The Anthropic API is rate limiting requests") from exc
        except self._sdk.APIStatusError as exc:
            log.warning("llm_error", provider=self.name, status=exc.status_code)
            raise ProviderError(f"The Anthropic API returned an error ({exc.status_code})") from exc
        except self._sdk.APIConnectionError as exc:
            raise ProviderError("The Anthropic API could not be reached") from exc
        if response.stop_reason == "refusal":
            raise ProviderError("The model declined to answer")
        return "".join(b.text for b in response.content if b.type == "text")


class OpenAICompatibleProvider:
    """OpenAI, or any server that speaks its chat API (Ollama, vLLM, Groq and others)."""

    name = "openai"

    def __init__(self) -> None:
        import openai

        s = get_settings()
        self.model = s.openai_model or ""
        self.label = f"OpenAI-compatible ({self.model})"
        self._sdk = openai
        self._client = openai.OpenAI(
            # Self-hosted servers often need no key, but the SDK insists on a value.
            api_key=s.openai_api_key.get_secret_value() if s.openai_api_key else "not-needed",
            base_url=s.openai_base_url,
            timeout=s.llm_timeout_seconds,
        )

    def generate(self, system: str, messages: list[ChatMessage]) -> str:
        try:
            response = self._client.chat.completions.create(
                model=self.model,
                messages=[{"role": "system", "content": system}, *messages],  # type: ignore[list-item]
            )
        except self._sdk.APIStatusError as exc:
            log.warning("llm_error", provider=self.name, status=exc.status_code)
            raise ProviderError(f"The model server returned an error ({exc.status_code})") from exc
        except self._sdk.APIConnectionError as exc:
            raise ProviderError("The model server could not be reached") from exc
        return (response.choices[0].message.content or "") if response.choices else ""


class LocalProvider:
    """A Hugging Face chat model running in this process."""

    name = "local"

    def __init__(self) -> None:
        self.model = get_settings().local_llm_model or ""
        self.label = f"Local ({self.model.split('/')[-1]})"
        self._lock = threading.Lock()
        self._loaded = None

    def _load(self):
        if self._loaded is None:
            from transformers import AutoModelForCausalLM, AutoTokenizer

            tokenizer = AutoTokenizer.from_pretrained(self.model)
            model = AutoModelForCausalLM.from_pretrained(self.model, dtype="auto").eval()
            self._loaded = (tokenizer, model)
        return self._loaded

    def generate(self, system: str, messages: list[ChatMessage]) -> str:
        import torch

        with self._lock:
            try:
                tokenizer, model = self._load()
            except (OSError, ValueError) as exc:
                log.warning("local_model_unavailable", model=self.model, error=str(exc)[:300])
                raise ProviderError("The local model could not be loaded") from exc
            inputs = tokenizer.apply_chat_template(
                [{"role": "system", "content": system}, *messages],
                add_generation_prompt=True,
                return_tensors="pt",
                return_dict=True,
            )
            with torch.inference_mode():
                out = model.generate(
                    **inputs,
                    max_new_tokens=320,
                    max_time=get_settings().llm_timeout_seconds,
                    do_sample=False,
                )
            return tokenizer.decode(
                out[0][inputs["input_ids"].shape[1] :], skip_special_tokens=True
            )


_FACTORIES = {
    "anthropic": AnthropicProvider,
    "openai": OpenAICompatibleProvider,
    "local": LocalProvider,
}


def _installed(module: str) -> bool:
    from importlib.util import find_spec

    return find_spec(module) is not None


def available() -> list[str]:
    s = get_settings()
    names = ["extractive"]
    if s.local_llm_model:
        names.append("local")
    if s.anthropic_api_key and _installed("anthropic"):
        names.append("anthropic")
    if s.openai_model and (s.openai_api_key or s.openai_base_url) and _installed("openai"):
        names.append("openai")
    return names


def default_provider() -> str:
    configured = get_settings().llm_provider
    return configured if configured in available() else "extractive"


def resolve(preferred: str | None) -> str:
    return preferred if preferred in available() else default_provider()


@lru_cache
def get_provider(name: str) -> Provider:
    return _FACTORIES[name]()


def label(name: str) -> str:
    return "Direct quotes" if name == "extractive" else get_provider(name).label
