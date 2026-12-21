"""Cloud fallback: OpenAI-compat wire format, SSE streaming, tool-call
accumulation, the fallback chain, and key-driven chain construction."""

import json

import httpx
import pytest

from hearth.config import Config, FallbackConfig
from hearth.runtime.cloud import (
    CLOUD_PROVIDERS,
    CloudProviderError,
    FallbackProvider,
    OpenAICompatProvider,
    build_cloud_chain,
)
from hearth.runtime.provider import ChatMessage, ChatResult, ToolCall
from hearth.storage.keychain import InMemorySecretStore


def _sse(*events: dict | str) -> str:
    lines = []
    for event in events:
        data = event if isinstance(event, str) else json.dumps(event)
        lines.append(f"data: {data}\n")
    lines.append("data: [DONE]\n")
    return "\n".join(lines)


def _delta(**delta) -> dict:
    return {"choices": [{"delta": delta}]}


def _provider(handler, provider_id="openai", model="gpt-test") -> OpenAICompatProvider:
    return OpenAICompatProvider(
        CLOUD_PROVIDERS[provider_id],
        api_key="sk-test",
        model=model,
        transport=httpx.MockTransport(handler),
    )


async def test_streams_content_with_auth_header():
    seen = {}
    chunks = []

    def handler(request):
        seen["auth"] = request.headers.get("authorization")
        seen["payload"] = json.loads(request.content)
        return httpx.Response(200, text=_sse(_delta(content="Hel"), _delta(content="lo")))

    provider = _provider(handler)
    result = await provider.chat(
        [ChatMessage("user", "hi")], on_chunk=lambda c: chunks.append(c.text)
    )
    assert result.content == "Hello"
    assert chunks == ["Hel", "lo"]
    assert seen["auth"] == "Bearer sk-test"
    assert seen["payload"]["model"] == "gpt-test"
    assert seen["payload"]["stream"] is True


async def test_tool_call_accumulated_across_chunks():
    def handler(request):
        return httpx.Response(
            200,
            text=_sse(
                _delta(tool_calls=[{"index": 0, "function": {"name": "get_weather"}}]),
                _delta(tool_calls=[{"index": 0, "function": {"arguments": '{"city": '}}]),
                _delta(tool_calls=[{"index": 0, "function": {"arguments": '"Dhaka"}'}}]),
            ),
        )

    result = await _provider(handler).chat([ChatMessage("user", "weather?")], tools=[{}])
    assert result.tool_calls == [ToolCall("get_weather", {"city": "Dhaka"})]


def test_wire_pairs_tool_results_with_synthesized_ids():
    provider = _provider(lambda r: httpx.Response(200, text=_sse()))
    wire = provider._to_wire(
        [
            ChatMessage("system", "rules"),
            ChatMessage("user", "do it"),
            ChatMessage("assistant", "", tool_calls=[ToolCall("files_list", {"path": "~"})]),
            ChatMessage("tool", "result body", tool_name="files_list"),
            ChatMessage("assistant", "done"),
        ]
    )
    assistant = wire[2]
    tool = wire[3]
    assert assistant["tool_calls"][0]["id"] == tool["tool_call_id"]
    assert json.loads(assistant["tool_calls"][0]["function"]["arguments"]) == {"path": "~"}
    assert "tool_name" not in tool  # OpenAI protocol uses ids, not names


def test_wire_images_as_parts_only_for_vision_models():
    vision = _provider(lambda r: httpx.Response(200), provider_id="gemini")
    wire = vision._to_wire([ChatMessage("user", "what is this?", images=["QUJD"])])
    parts = wire[0]["content"]
    assert parts[0] == {"type": "text", "text": "what is this?"}
    assert parts[1]["image_url"]["url"].endswith("QUJD")

    text_only = _provider(lambda r: httpx.Response(200), provider_id="deepseek")
    wire = text_only._to_wire([ChatMessage("user", "what is this?", images=["QUJD"])])
    assert isinstance(wire[0]["content"], str)
    assert "cannot see images" in wire[0]["content"]


async def test_auth_error_mentions_api_key():
    provider = _provider(lambda r: httpx.Response(401, text='{"error": "bad key"}'))
    with pytest.raises(CloudProviderError, match="API key"):
        await provider.chat([ChatMessage("user", "hi")])


async def test_fallback_skips_failed_provider_before_output():
    def broken(request):
        return httpx.Response(500, text="server error")

    def working(request):
        return httpx.Response(200, text=_sse(_delta(content="answer")))

    switches = []
    chain = FallbackProvider(
        [_provider(broken), _provider(working, provider_id="deepseek")],
        on_switch=switches.append,
    )
    result = await chain.chat([ChatMessage("user", "hi")])
    assert result.content == "answer"
    assert switches == ["OpenAI"]


async def test_fallback_does_not_retry_after_streamed_output():
    class MidStreamFailer(OpenAICompatProvider):
        async def chat(self, messages, tools=None, on_chunk=None):
            if on_chunk:
                on_chunk(type("C", (), {"text": "partial"})())
            raise CloudProviderError("died mid-stream")

    untouched = []

    def second(request):
        untouched.append(request)
        return httpx.Response(200, text=_sse(_delta(content="x")))

    chain = FallbackProvider(
        [
            MidStreamFailer(CLOUD_PROVIDERS["openai"], "k", "m"),
            _provider(second, provider_id="deepseek"),
        ]
    )
    with pytest.raises(CloudProviderError, match="mid-stream"):
        await chain.chat([ChatMessage("user", "hi")], on_chunk=lambda c: None)
    assert untouched == []


async def test_fallback_raises_when_all_fail():
    provider = _provider(lambda r: httpx.Response(503, text="down"))
    with pytest.raises(CloudProviderError, match="All cloud fallbacks failed"):
        await FallbackProvider([provider]).chat([ChatMessage("user", "hi")])


def test_build_cloud_chain_respects_keys_and_order():
    secrets = InMemorySecretStore()
    secrets.set("cloud_nvidia_api_key", "nv-key")
    secrets.set("cloud_gemini_api_key", "gm-key")
    chain = build_cloud_chain(FallbackConfig(order=["nvidia", "gemini", "openai"]), secrets)
    assert [p.label for p in chain] == ["NVIDIA", "Google Gemini"]
    assert chain[0].model == "nvidia/llama-3.1-nemotron-70b-instruct"

    assert build_cloud_chain(FallbackConfig(), InMemorySecretStore()) == []


def test_fallback_config_round_trips_through_toml(tmp_path):
    config = Config()
    config.fallback.enabled = True
    config.fallback.order = ["deepseek", "gemini"]
    path = tmp_path / "config.toml"
    config.save(path)
    reloaded = Config.load(path)
    assert reloaded.fallback.enabled is True
    assert reloaded.fallback.order == ["deepseek", "gemini"]


async def test_chat_result_protocol_shape():
    provider = _provider(lambda r: httpx.Response(200, text=_sse(_delta(content="ok"))))
    result = await provider.chat([ChatMessage("user", "hi")])
    assert isinstance(result, ChatResult) and result.done


# ---- primary cloud model selection (model picker) ----


def test_configured_model_maps_every_known_provider():
    from hearth.runtime.cloud import configured_model

    fallback = FallbackConfig()
    assert configured_model(fallback, "gemini") == fallback.gemini_model
    assert configured_model(fallback, "openai") == fallback.openai_model
    assert configured_model(fallback, "deepseek") == fallback.deepseek_model
    assert configured_model(fallback, "nvidia") == fallback.nvidia_model
    assert configured_model(fallback, "nope") == ""


def test_build_primary_provider_requires_stored_key():
    from hearth.runtime.cloud import build_primary_provider

    secrets = InMemorySecretStore()
    assert build_primary_provider("gemini", "gemini-2.5-flash", secrets) is None

    secrets.set(CLOUD_PROVIDERS["gemini"].key_name, "key-123")
    provider = build_primary_provider("gemini", "gemini-2.5-flash", secrets)
    assert provider is not None
    assert provider.label == "Google Gemini"
    assert provider.model == "gemini-2.5-flash"


def test_build_primary_provider_unknown_id_is_none():
    from hearth.runtime.cloud import build_primary_provider

    assert build_primary_provider("mystery", "m", InMemorySecretStore()) is None


async def test_tool_call_metadata_round_trips():
    """Gemini 3.x requires its thought_signature echoed back verbatim.

    The provider must carry the tool call's id and opaque ``extra_content``
    through ChatResult and back onto the next request's assistant turn.
    Without this, Gemini rejects the follow-up with HTTP 400 and multi-step
    tool use — most of what Hearth does — fails on the second step.
    """
    signature = {"google": {"thought_signature": "SIG-ABC"}}
    sent: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        sent.update(json.loads(request.content))
        return httpx.Response(
            200,
            text=_sse(
                _delta(
                    tool_calls=[
                        {
                            "index": 0,
                            "id": "call_real_42",
                            "extra_content": signature,
                            "function": {"name": "files_read", "arguments": '{"path":"a"}'},
                        }
                    ]
                )
            ),
        )

    provider = _provider(handler)
    result = await provider.chat([ChatMessage("user", "read a")])

    call = result.tool_calls[0]
    assert call.id == "call_real_42"
    assert call.extra == signature

    # Feed it back the way the agent loop does.
    await provider.chat(
        [
            ChatMessage("user", "read a"),
            ChatMessage("assistant", "", tool_calls=[call]),
            ChatMessage("tool", "contents of a", tool_name="files_read"),
        ]
    )
    assistant = [m for m in sent["messages"] if m.get("tool_calls")][0]
    wire_call = assistant["tool_calls"][0]
    assert wire_call["extra_content"] == signature
    assert wire_call["id"] == "call_real_42"
    # The tool result must reference that same id, not a synthesised one.
    tool_msg = [m for m in sent["messages"] if m.get("role") == "tool"][0]
    assert tool_msg["tool_call_id"] == "call_real_42"


async def test_tool_calls_without_metadata_still_work():
    """Providers that send no id or extra_content keep the old behaviour."""
    sent: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        sent.update(json.loads(request.content))
        return httpx.Response(
            200,
            text=_sse(
                _delta(
                    tool_calls=[
                        {"index": 0, "function": {"name": "files_read", "arguments": "{}"}}
                    ]
                )
            ),
        )

    provider = _provider(handler)
    result = await provider.chat([ChatMessage("user", "go")])
    call = result.tool_calls[0]
    assert call.id == "" and call.extra == {}

    await provider.chat(
        [
            ChatMessage("assistant", "", tool_calls=[call]),
            ChatMessage("tool", "ok", tool_name="files_read"),
        ]
    )
    wire_call = [m for m in sent["messages"] if m.get("tool_calls")][0]["tool_calls"][0]
    assert wire_call["id"] == "call_0"
    assert "extra_content" not in wire_call


async def test_openai_compat_opt_in_generation_controls():
    """temperature/seed/reasoning_effort/extra_body are sent only when set."""
    sent_default: dict = {}
    sent_custom: dict = {}

    def default_handler(request: httpx.Request) -> httpx.Response:
        sent_default.update(json.loads(request.content))
        return httpx.Response(200, text=_sse(_delta(content="ok")))

    def custom_handler(request: httpx.Request) -> httpx.Response:
        sent_custom.update(json.loads(request.content))
        return httpx.Response(200, text=_sse(_delta(content="ok")))

    await _provider(default_handler).chat([ChatMessage("user", "hi")])
    assert "temperature" not in sent_default
    assert "seed" not in sent_default
    assert "reasoning_effort" not in sent_default

    custom = OpenAICompatProvider(
        CLOUD_PROVIDERS["gemini"],
        api_key="sk-test",
        model="gemini-4-hydrogen",
        transport=httpx.MockTransport(custom_handler),
        temperature=0.0,
        reasoning_effort="low",
        extra_body={"top_p": 1.0},
    )
    await custom.chat([ChatMessage("user", "hi")], seed=42)
    assert sent_custom["temperature"] == 0.0
    assert sent_custom["seed"] == 42
    assert sent_custom["reasoning_effort"] == "low"
    assert sent_custom["top_p"] == 1.0


async def test_openai_responses_provider_round_trips_tools():
    """OpenAIResponsesProvider translates schemas, reasoning, and tool loops."""
    from hearth.runtime.cloud import OpenAIResponsesProvider

    seen: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path.endswith("/responses")
        seen.append(json.loads(request.content))
        if len(seen) == 1:
            return httpx.Response(
                200,
                json={
                    "output": [
                        {
                            "type": "function_call",
                            "call_id": "call_abc",
                            "name": "files_read",
                            "arguments": '{"path": "notes.txt"}',
                        }
                    ]
                },
            )
        return httpx.Response(
            200,
            json={
                "output": [
                    {
                        "type": "message",
                        "content": [{"type": "output_text", "text": "Summary ready."}],
                    }
                ]
            },
        )

    provider = OpenAIResponsesProvider(
        CLOUD_PROVIDERS["openai"],
        api_key="sk-test",
        model="gpt-6.1-terra",
        transport=httpx.MockTransport(handler),
        reasoning_effort="low",
    )
    tools = [
        {
            "type": "function",
            "function": {
                "name": "files_read",
                "description": "Read a file",
                "parameters": {"type": "object", "properties": {"path": {"type": "string"}}},
            },
        }
    ]
    first = await provider.chat(
        [ChatMessage("system", "You are Hearth."), ChatMessage("user", "read notes")],
        tools=tools,
    )
    assert first.tool_calls == [ToolCall("files_read", {"path": "notes.txt"}, id="call_abc")]
    assert seen[0]["instructions"] == "You are Hearth."
    assert seen[0]["reasoning"] == {"effort": "low"}
    assert "temperature" not in seen[0]
    assert seen[0]["tools"][0]["name"] == "files_read"

    second = await provider.chat(
        [
            ChatMessage("system", "You are Hearth."),
            ChatMessage("user", "read notes"),
            ChatMessage("assistant", "", tool_calls=first.tool_calls),
            ChatMessage("tool", "hello world", tool_name="files_read"),
        ],
        tools=tools,
    )
    assert second.content == "Summary ready."
    assert any(
        item.get("type") == "function_call_output" and item.get("call_id") == "call_abc"
        for item in seen[1]["input"]
    )
