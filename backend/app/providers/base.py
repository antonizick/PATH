"""Provider-neutral types and the LLMProvider Protocol.

``ChatResult`` and ``ModelRole`` live here (not in ollama_client) so both
providers and the back-compat shim can import them without a cycle. The
provider methods take a concrete ``model`` string — role→model resolution is the
router's job, so providers stay stateless about roles.
"""

from collections.abc import Iterator
from dataclasses import dataclass
from enum import Enum
from typing import Any, Optional, Protocol, runtime_checkable


@dataclass
class ChatResult:
    content: str
    model: str = ""
    eval_count: int = 0  # output/generated tokens
    prompt_eval_count: int = 0  # input/prompt tokens
    total_duration_ns: int = 0

    @property
    def duration_ms(self) -> int:
        return self.total_duration_ns // 1_000_000


class ModelRole(str, Enum):
    professor = "professor"
    fast = "fast"
    embed = "embed"
    # Narration for lesson decks. Not an LLM lane — it resolves to a TTS engine
    # (piper | xtts | polly), but it lives here so the Admin model router is the
    # single place every AI resource is chosen. See docs/history/LESSON_MEDIA_PLAN Phase 7.
    speech = "speech"


@runtime_checkable
class LLMProvider(Protocol):
    """The method surface every call site already uses, keyed by model string.

    Message shape is the Ollama-style ``[{"role", "content"}]`` list; providers
    translate internally. ``options`` is the Ollama-style options dict
    (temperature, num_predict, top_p, …); providers map what they support.
    """

    def chat_with_meta(
        self,
        messages: list[dict[str, str]],
        model: str,
        *,
        options: Optional[dict[str, Any]] = None,
        json_mode: bool = False,
        think: Optional[bool] = None,
        extra_fields: Optional[dict[str, Any]] = None,
    ) -> ChatResult: ...

    def chat_stream(
        self,
        messages: list[dict[str, str]],
        model: str,
        *,
        options: Optional[dict[str, Any]] = None,
        meta: Optional[dict[str, Any]] = None,
        extra_fields: Optional[dict[str, Any]] = None,
    ) -> Iterator[str]: ...

    def chat_stream_to_result(
        self,
        messages: list[dict[str, str]],
        model: str,
        *,
        options: Optional[dict[str, Any]] = None,
        on_token: Optional[callable] = None,
        extra_fields: Optional[dict[str, Any]] = None,
    ) -> ChatResult: ...

    def generate_json(
        self,
        messages: list[dict[str, str]],
        model: str,
        *,
        options: Optional[dict[str, Any]] = None,
        extra_fields: Optional[dict[str, Any]] = None,
    ) -> str: ...

    def generate_json_stream(
        self,
        messages: list[dict[str, str]],
        model: str,
        *,
        options: Optional[dict[str, Any]] = None,
        on_token: Optional[callable] = None,
        extra_fields: Optional[dict[str, Any]] = None,
    ) -> str: ...

    def embed(self, text: str, model: str) -> list[float]: ...

    def batch_embed(self, texts: list[str], model: str) -> list[list[float]]: ...

    def health(self) -> dict[str, Any]: ...
