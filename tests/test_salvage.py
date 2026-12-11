"""Salvage complete items from truncated JSON instead of dropping the reply."""
import salvage


def test_array_items_stop_at_cut():
    text = '{"artifacts": [{"content": "a"}, {"content": "b"}, {"content": "c'
    assert salvage.array_items(text, "artifacts") == [{"content": "a"}, {"content": "b"}]


def test_top_level_array():
    assert salvage.array_items('[1, 2, {"x": 3}, [4') == [1, 2, {"x": 3}]


def test_object_salvage_mixed_fields():
    text = ('{"translations": [{"id": "a", "outcome": "model"}], "compressed_models": '
            '[{"text": "m1", "sources": ["a"]}], "no_add": false, "new_open_knots": [{"text": "k1"}, {"te')
    out = salvage.salvage(text, ["translations", "compressed_models", "new_open_knots"], bool_keys=("no_add",))
    assert out["translations"][0]["id"] == "a"
    assert out["compressed_models"] == [{"text": "m1", "sources": ["a"]}]
    assert out["new_open_knots"] == [{"text": "k1"}]
    assert out["no_add"] is False


def test_string_field_and_garbage():
    assert salvage.string_field('{"synthesis": "done", "actions": [', "synthesis") == "done"
    assert salvage.salvage("garbage", ["actions"]) == {}
    assert salvage.loads("garbage") is None


def test_loads_extracts_embedded_object():
    assert salvage.loads('Here: {"a": 1} end') == {"a": 1}
