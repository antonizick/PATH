"""OpenAI-compatible provider against a fake server (Phase 04 task 1; no network).

Covers chat, SSE streaming, JSON mode and its prompt fallback, reasoning
handling (switch off, learn refusals, strip text), errors and retries, empty
output, embeddings, the model list, OpenRouter headers, and key redaction.
"""

from __future__ import annotations

import json

import httpx
import pytest

from app.providers.openai_compat import (
    EmptyOutputError,
    OpenAICompatError,
    OpenAICompatProvider,
    parse_pricing,
)

KEY = "sk-or-v1-0123456789abcdefSECRET"
MSGS = [{"role": "system", "content": "Be brief."}, {"role": "user", "content": "Hi"}]


class FakeServer:
    """Records requests; answers from a queue of (status, body | callable)."""

    def __init__(self, *responses):
        self.responses = list(responses)
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        status, body = self.responses.pop(0) if len(self.responses) > 1 else self.responses[0]
        if callable(body):
            body = body(request)
        if isinstance(body, (dict, list)):
            return httpx.Response(status, json=body)
        return httpx.Response(status, text=body, headers={"content-type": "text/event-stream"})

    def body(self, i: int = -1) -> dict:
        return json.loads(self.requests[i].content)


def provider(server: FakeServer, preset: str = "custom", key: str = KEY, **kw):
    return OpenAICompatProvider(
        "http://fake/v1" if preset == "custom" else "",
        key,
        preset,
        transport=httpx.MockTransport(server),
        sleep=lambda _s: None,
        **kw,
    )


def completion(content, finish="stop", **message):
    return {
        "model": "m",
        "choices": [{"message": {"content": content, **message}, "finish_reason": finish}],
        "usage": {"prompt_tokens": 7, "completion_tokens": 3},
    }


def sse(*events) -> str:
    return "".join(f"data: {json.dumps(e)}\n\n" for e in events) + "data: [DONE]\n\n"


def delta(content=None, finish=None, **extra):
    d = {"content": content} if content is not None else {}
    d.update(extra)
    return {"model": "m", "choices": [{"delta": d, "finish_reason": finish}]}


def test_chat_maps_options_and_usage():
    s = FakeServer((200, completion("Hello")))
    r = provider(s).chat_with_meta(
        MSGS, "m", options={"num_predict": 50, "temperature": 0.2, "num_ctx": 8192, "stop": "X"}
    )
    assert r.content == "Hello" and r.eval_count == 3 and r.prompt_eval_count == 7
    body = s.body()
    assert body["max_tokens"] == 50 and body["temperature"] == 0.2 and body["stop"] == ["X"]
    assert "num_ctx" not in body  # Ollama-only knobs are dropped
    assert body["messages"][0] == {"role": "system", "content": "Be brief."}
    assert s.requests[0].headers["authorization"] == f"Bearer {KEY}"
    assert s.requests[0].url.path == "/v1/chat/completions"


def test_reasoning_off_by_default_per_dialect():
    s = FakeServer((200, completion("ok")))
    provider(s).chat_with_meta(MSGS, "m")
    assert s.body()["reasoning_effort"] == "none"
    s2 = FakeServer((200, completion("ok")))
    provider(s2, "openrouter").chat_with_meta(MSGS, "m")
    assert s2.body()["reasoning"] == {"enabled": False}
    s3 = FakeServer((200, completion("ok")))
    provider(s3).chat_with_meta(MSGS, "m", think=True)
    assert "reasoning_effort" not in s3.body() and "reasoning" not in s3.body()


def test_refused_reasoning_switch_is_learned_per_model():
    s = FakeServer(
        (400, {"error": {"message": "Unsupported parameter: reasoning_effort"}}),
        (200, completion("ok")),
    )
    p = provider(s)
    assert p.chat_with_meta(MSGS, "m").content == "ok"
    assert "reasoning_effort" not in s.body(-1)
    p.chat_with_meta(MSGS, "m")
    assert len(s.requests) == 3  # learned: no second refusal


def test_openrouter_mandatory_reasoning_uses_low_effort_with_room():
    s = FakeServer(
        (400, {"error": {"message": "Reasoning is mandatory for this endpoint"}}),
        (200, completion("ok")),
    )
    provider(s, "openrouter").chat_with_meta(MSGS, "m", options={"num_predict": 100})
    assert s.body(-1)["reasoning"] == {"effort": "low", "exclude": True}
    assert s.body(-1)["max_tokens"] == 100 + 4096


def test_reasoning_text_is_never_returned():
    s = FakeServer((200, completion("<think>secret plan</think>Answer", reasoning="more")))
    assert provider(s).chat_with_meta(MSGS, "m").content == "Answer"


def test_empty_output_at_token_limit_raises():
    s = FakeServer((200, completion("", finish="length", reasoning="thinking...")))
    with pytest.raises(EmptyOutputError, match="no visible text"):
        provider(s).chat_with_meta(MSGS, "m")
    # an empty answer that ended normally is just empty
    s2 = FakeServer((200, completion("", finish="stop")))
    assert provider(s2).chat_with_meta(MSGS, "m").content == ""


def test_json_mode_and_fallback_to_directive():
    s = FakeServer((200, completion('```json\n{"a": 1}\n```')))
    assert provider(s).generate_json(MSGS, "m") == '{"a": 1}'
    assert s.body()["response_format"] == {"type": "json_object"}
    s2 = FakeServer(
        (400, {"error": {"message": "response_format is not supported by this model"}}),
        (200, completion('{"a": 1}')),
    )
    p = provider(s2)
    p._reasoning["m"] = {}  # isolate the JSON fallback from the reasoning one
    assert p.generate_json(MSGS, "m") == '{"a": 1}'
    last = s2.body(-1)
    assert "response_format" not in last
    assert "valid JSON" in last["messages"][0]["content"]


def test_stream_yields_content_drops_reasoning_and_think_spans():
    stream = sse(
        delta(reasoning="hidden"),
        delta("<thi"),  # a tag split across chunks is still recognised
        delta("nk>plan</th"),
        delta("ink>Hel"),
        delta("lo <think>x"),
        delta("y</think> world"),
        delta(None, finish="stop"),
        {"usage": {"prompt_tokens": 9, "completion_tokens": 4}, "choices": []},
    )
    s = FakeServer((200, stream))
    meta: dict = {}
    out = "".join(provider(s).chat_stream(MSGS, "m", meta=meta))
    assert out == "Hello  world"
    assert meta["eval_count"] == 4 and meta["prompt_eval_count"] == 9
    assert s.body()["stream"] is True and s.body()["stream_options"] == {"include_usage": True}


def test_think_filter_holds_partial_tags_only():
    from app.providers.openai_compat import _ThinkFilter

    f = _ThinkFilter()
    assert f.feed("a <") == "a "  # "<" might open a tag
    assert f.feed("b") == "<b"  # it did not
    assert f.feed("x<think") == "x"
    assert f.feed("> gone </think>y") == "y"
    assert f.feed("<thi") == "" and f.flush() == "<thi"  # an unfinished tag at the end is text


def test_stream_to_result_and_empty_stream_cut_off():
    s = FakeServer((200, sse(delta("a"), delta("b", finish="stop"))))
    ticks = []
    r = provider(s).chat_stream_to_result(MSGS, "m", on_token=lambda t, n: ticks.append(n))
    assert r.content == "ab"
    s2 = FakeServer((200, sse(delta(reasoning="..."), delta(None, finish="length"))))
    with pytest.raises(EmptyOutputError):
        list(provider(s2).chat_stream(MSGS, "m"))


def test_stream_error_event():
    s = FakeServer((200, sse(delta("a"), {"error": {"message": f"boom {KEY}"}})))
    with pytest.raises(OpenAICompatError) as exc:
        list(provider(s).chat_stream(MSGS, "m"))
    assert KEY not in str(exc.value)


def test_json_stream_fences_stripped():
    s = FakeServer((200, sse(delta("```json\n"), delta('{"x":2}'), delta("\n```", finish="stop"))))
    assert provider(s).generate_json_stream(MSGS, "m") == '{"x":2}'


@pytest.mark.parametrize(
    ("status", "needle"),
    [(401, "rejected the API key"), (402, "out of credit"), (404, "no such model")],
)
def test_http_errors_are_actionable_and_redacted(status, needle):
    s = FakeServer((status, {"error": {"message": f"bad key {KEY} for Bearer {KEY}"}}))
    with pytest.raises(OpenAICompatError) as exc:
        provider(s).chat_with_meta(MSGS, "m")
    assert needle in str(exc.value)
    assert KEY not in str(exc.value) and "SECRET" not in str(exc.value)
    assert exc.value.status == status


def test_retries_429_and_5xx_then_succeeds_or_gives_up():
    s = FakeServer((429, {"error": "slow down"}), (503, "busy"), (200, completion("ok")))
    assert provider(s).chat_with_meta(MSGS, "m").content == "ok"
    assert len(s.requests) == 3
    s2 = FakeServer((500, {"error": {"message": "down"}}))
    with pytest.raises(OpenAICompatError, match="HTTP 500"):
        provider(s2).chat_with_meta(MSGS, "m")
    assert len(s2.requests) == 3  # bounded


def test_unreachable_server_message():
    def refuse(request):
        raise httpx.ConnectError("refused", request=request)

    p = OpenAICompatProvider(
        "http://fake/v1", KEY, transport=httpx.MockTransport(refuse), sleep=lambda _s: None
    )
    with pytest.raises(OpenAICompatError, match="Cannot reach"):
        p.chat_with_meta(MSGS, "m")
    assert p.health()["reachable"] is False


def test_embeddings_batched_and_ordered():
    def answer(request):
        texts = json.loads(request.content)["input"]
        data = [{"index": i, "embedding": [float(i), 1.0]} for i in range(len(texts))]
        return {"data": list(reversed(data))}

    s = FakeServer((200, answer))
    vecs = provider(s).batch_embed([f"t{i}" for i in range(70)], "e")
    assert len(vecs) == 70 and vecs[0] == [0.0, 1.0] and vecs[64] == [0.0, 1.0]
    assert len(s.requests) == 2  # 64 + 6
    assert provider(FakeServer((200, answer))).embed("x", "e") == [0.0, 1.0]


def test_embeddings_unsupported_and_wrong_count():
    with pytest.raises(OpenAICompatError, match="does not serve embeddings"):
        provider(FakeServer((404, {"error": "no"}))).embed("x", "e")
    with pytest.raises(OpenAICompatError, match="returned 1 embeddings for 2"):
        provider(FakeServer((200, {"data": [{"index": 0, "embedding": [1.0]}]}))).batch_embed(
            ["a", "b"], "e"
        )


def test_models_health_and_openrouter_headers():
    listing = {"data": [{"id": "a/x"}, {"id": "b/y"}, {"no": "id"}]}
    s = FakeServer((200, listing))
    p = provider(s, "openrouter", app_url="https://example.org/path", app_title="PATH")
    h = p.health()
    assert h["reachable"] and h["models"] == 2 and h["base_url"] == "https://openrouter.ai/api/v1"
    req = s.requests[0]
    assert req.headers["HTTP-Referer"] == "https://example.org/path"
    assert req.headers["X-OpenRouter-Title"] == "PATH"
    p.list_models(embeddings=True)
    assert s.requests[-1].url.path == "/api/v1/embeddings/models"
    # no attribution headers anywhere but OpenRouter, and none when unset
    s2 = FakeServer((200, listing))
    provider(s2, app_url="https://example.org", app_title="PATH").list_models()
    assert "HTTP-Referer" not in s2.requests[0].headers
    assert "X-OpenRouter-Title" not in s2.requests[0].headers


def test_no_key_sends_no_authorization():
    s = FakeServer((200, completion("ok")))
    provider(s, key="").chat_with_meta(MSGS, "m")
    assert "authorization" not in s.requests[0].headers


def test_parse_pricing():
    assert parse_pricing({"prompt": "0.0000001", "completion": "0.0000005"}) == (0.1, 0.5)
    assert parse_pricing({"prompt": "-1", "completion": "-1"}) == (None, None)
    assert parse_pricing({"prompt": "x"}) == (None, None)
    assert parse_pricing(None) == (None, None)
