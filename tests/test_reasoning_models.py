"""Request shaping for classic vs reasoning models (api_client.build_request + adaptation)."""
import httpx
import pytest
from unittest.mock import patch, MagicMock
from openai import BadRequestError

import api_client
from api_client import build_request, chat_completion, APIClientError

MSGS = [{"role": "system", "content": "sys"}, {"role": "user", "content": "hi"}]


@pytest.fixture(autouse=True)
def clean_caps():
    api_client.reset_capabilities()
    with patch("api_client.OPENAI_TOKEN_PARAM", "auto"), \
         patch("api_client.OPENAI_REASONING_MODELS", ["gpt-5*", "gpt-6*", "o1*", "o3*", "o4*"]), \
         patch("api_client.OPENAI_REASONING_HEADROOM", 4000):
        yield
    api_client.reset_capabilities()


def bad_request(msg):
    resp = httpx.Response(400, request=httpx.Request("POST", "https://gw.test/v1/chat/completions"))
    return BadRequestError(msg, response=resp, body=None)


def ok(content='{"ok": true}'):
    r = MagicMock()
    r.choices = [MagicMock()]
    r.choices[0].message.content = content
    return r


def test_classic_model_unchanged():
    kw = build_request("DeepSeek-V4-Pro", MSGS, 0.95, 100)
    assert kw["temperature"] == 0.95
    assert kw["max_tokens"] == 100
    assert "max_completion_tokens" not in kw and "reasoning_effort" not in kw
    assert kw["messages"] == MSGS
    assert kw["response_format"] == {"type": "json_object"}


def test_classic_model_ignores_effort():
    kw = build_request("DeepSeek-V4-Pro", MSGS, 1.2, 100, reasoning_effort="low")
    assert kw["temperature"] == 1.2 and "reasoning_effort" not in kw


def test_reasoning_model_uses_max_completion_tokens():
    kw = build_request("gpt-5.6-terra", MSGS, 0.95, 100)
    assert kw["max_completion_tokens"] == 100 and "max_tokens" not in kw
    assert kw["temperature"] == 0.95  # kept until the model refuses it


def test_reasoning_effort_drops_temperature_adds_headroom_and_hint():
    kw = build_request("gpt-5.4", MSGS, 0.4, 100, reasoning_effort="low")
    assert "temperature" not in kw
    assert kw["reasoning_effort"] == "low"
    assert kw["max_completion_tokens"] == 4100
    assert "low divergence" in kw["messages"][0]["content"]


def test_effort_none_keeps_temperature():
    kw = build_request("gpt-5.4", MSGS, 0.95, 100, reasoning_effort="none")
    assert kw["temperature"] == 0.95 and kw["max_completion_tokens"] == 100


def test_forced_token_param():
    with patch("api_client.OPENAI_TOKEN_PARAM", "max_tokens"):
        assert "max_tokens" in build_request("gpt-5.4", MSGS, 0.5, 10)


def _call(client, model):
    with patch("api_client.OPENAI_API_KEY", "test-key"), \
         patch("api_client.get_client", return_value=client):
        return chat_completion(MSGS, temperature=0.95, max_tokens=100, model=model, max_retries=1)


def test_learns_max_completion_tokens_from_400():
    client = MagicMock()
    client.chat.completions.create.side_effect = [
        bad_request("Unsupported parameter: 'max_tokens' is not supported with this model. "
                    "Use 'max_completion_tokens' instead."),
        ok(),
    ]
    assert _call(client, "unlisted-model") == '{"ok": true}'
    second = client.chat.completions.create.call_args_list[1].kwargs
    assert second["max_completion_tokens"] == 100 and "max_tokens" not in second


def test_learns_temperature_refusal_and_remembers_it():
    client = MagicMock()
    client.chat.completions.create.side_effect = [
        bad_request("Unsupported value: 'temperature' does not support 0.95 with this model. "
                    "Only the default (1) value is supported."),
        ok(),
    ]
    assert _call(client, "gpt-5.6-luna") == '{"ok": true}'
    second = client.chat.completions.create.call_args_list[1].kwargs
    assert "temperature" not in second
    assert "high divergence" in second["messages"][0]["content"]
    assert "temperature" not in build_request("gpt-5.6-luna", MSGS, 0.95, 100)


def test_unrelated_400_is_not_retried():
    client = MagicMock()
    client.chat.completions.create.side_effect = bad_request("context_length_exceeded")
    with pytest.raises(APIClientError):
        _call(client, "gpt-5.4")
    assert client.chat.completions.create.call_count == 1
