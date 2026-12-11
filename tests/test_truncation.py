"""finish_reason "length": one retry with twice the budget, then flagged for salvage."""
from unittest.mock import patch, MagicMock

import api_client
from api_client import chat_completion

MSGS = [{"role": "user", "content": "hi"}]


def _resp(content, finish):
    r = MagicMock()
    r.choices = [MagicMock()]
    r.choices[0].message.content = content
    r.choices[0].finish_reason = finish
    r.usage.prompt_tokens = 10
    r.usage.completion_tokens = 20
    r.usage.completion_tokens_details.reasoning_tokens = 0
    return r


def _call(client):
    with patch("api_client.OPENAI_API_KEY", "k"), patch("api_client.get_client", return_value=client):
        return chat_completion(MSGS, temperature=0.5, max_tokens=100, model="DeepSeek-V4-Pro",
                               max_retries=1, return_meta=True)


def test_length_retries_once_with_double_budget():
    client = MagicMock()
    client.chat.completions.create.side_effect = [_resp('{"a": [1, 2', "length"), _resp('{"a": [1, 2]}', "stop")]
    content, meta = _call(client)
    assert content == '{"a": [1, 2]}'
    assert client.chat.completions.create.call_args_list[1].kwargs["max_tokens"] == 200
    assert meta["truncated"] is False and meta["max_tokens"] == 200
    assert meta["usage"]["completion_tokens"] == 20


def test_still_truncated_is_flagged_not_dropped():
    client = MagicMock()
    client.chat.completions.create.side_effect = [_resp('{"a": [1', "length"), _resp('{"a": [1, 2', "length")]
    content, meta = _call(client)
    assert content == '{"a": [1, 2' and meta["truncated"] is True
    assert client.chat.completions.create.call_count == 2


def test_plain_string_by_default():
    client = MagicMock()
    client.chat.completions.create.return_value = _resp("ok", "stop")
    with patch("api_client.OPENAI_API_KEY", "k"), patch("api_client.get_client", return_value=client):
        assert chat_completion(MSGS, temperature=0.5, max_tokens=10, model="m", max_retries=1) == "ok"


def test_split_meta_tolerates_strings():
    assert api_client.split_meta("x") == ("x", {})
    assert api_client.split_meta(("x", {"truncated": True})) == ("x", {"truncated": True})
