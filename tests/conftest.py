"""Test isolation: every test gets its own memory, ledger, state and archive, no embeddings,
and no network (an unmocked LLM or embedding call fails instead of spending tokens)."""
import pytest


class _NoNetwork:
    def __init__(self, *args, **kwargs):
        pass

    def __getattr__(self, name):
        raise RuntimeError("network call in tests: mock chat_completion / get_client / embeddings")


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch, request):
    import config
    import memory_manager
    import api_client
    import embeddings
    import divergent_generator
    import tension_controller

    mem, scratch = tmp_path / "memory", tmp_path / "scratch"
    paths = {
        "MEMORY_DIR": str(mem),
        "SCRATCH_DIR": str(scratch),
        "CRYSTALLIZED_FILE": str(mem / "crystallized.json"),
        "OPEN_KNOTS_FILE": str(mem / "open_knots.json"),
        "SCRATCH_FILE": str(scratch / "last_cycle.json"),
    }
    checks_defaults = request.node.fspath.basename == "test_config.py"
    for name, value in paths.items():
        if not checks_defaults:
            monkeypatch.setattr(config, name, value)
        monkeypatch.setattr(memory_manager, name, value)
    monkeypatch.setattr(config, "LEDGER_FILE", str(mem / "ledger.jsonl"))
    monkeypatch.setattr(config, "STATE_FILE", str(mem / "state.json"))
    monkeypatch.setattr(config, "ARCHIVE_DIR", str(tmp_path / "archive"))

    for module in (config, divergent_generator, tension_controller):
        monkeypatch.setattr(module, "USE_EMBEDDINGS", False)
    monkeypatch.setattr(embeddings, "EMBEDDINGS_CACHE_FILE", mem / "embeddings_cache.json")
    monkeypatch.setattr(embeddings, "_cache", None)

    monkeypatch.setattr(api_client, "OpenAI", _NoNetwork)
    monkeypatch.setattr("openai.OpenAI", _NoNetwork)
    api_client.reset_capabilities()
    yield tmp_path
