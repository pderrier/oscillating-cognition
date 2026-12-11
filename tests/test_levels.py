"""Model / reasoning-effort resolution per role and level (config.resolve_role)."""
import pytest
from unittest.mock import patch

import config
from config import resolve_role


@pytest.fixture(autouse=True)
def clean_env():
    with patch.multiple(config, OPENAI_MODEL=None, OSC_DG_MODEL=None, OSC_CC_MODEL=None,
                        OSC_GROUNDING_MODEL=None, OSC_DG_EFFORT=None, OSC_CC_EFFORT=None,
                        OSC_LEVEL="medium", OSC_MODEL_SOL="sol", OSC_MODEL_TERRA="terra",
                        OSC_MODEL_LUNA="luna"):
        yield


def test_medium_default():
    assert resolve_role("dg") == ("luna", None)
    assert resolve_role("cc") == ("terra", "low")
    assert resolve_role("grounding") == ("terra", "low")


def test_high_and_low():
    assert resolve_role("dg", "high") == ("terra", None)
    assert resolve_role("cc", "high") == ("sol", "medium")
    assert resolve_role("cc", "low") == ("luna", None)


def test_env_level():
    with patch.object(config, "OSC_LEVEL", "high"):
        assert resolve_role("cc")[0] == "sol"


def test_openai_model_applies_to_all_roles():
    with patch.object(config, "OPENAI_MODEL", "DeepSeek-V4-Pro"):
        assert {resolve_role(r)[0] for r in ("dg", "cc", "grounding")} == {"DeepSeek-V4-Pro"}


def test_role_override_beats_openai_model():
    with patch.multiple(config, OPENAI_MODEL="DeepSeek-V4-Pro", OSC_CC_MODEL="custom"):
        assert resolve_role("cc")[0] == "custom"
        assert resolve_role("dg")[0] == "DeepSeek-V4-Pro"


def test_per_call_level_beats_env_models():
    with patch.multiple(config, OPENAI_MODEL="DeepSeek-V4-Pro", OSC_CC_MODEL="custom"):
        assert resolve_role("cc", "high")[0] == "sol"


def test_effort_override():
    with patch.object(config, "OSC_CC_EFFORT", "high"):
        assert resolve_role("cc", "low") == ("luna", "high")


def test_unknown_level_and_role():
    with pytest.raises(ValueError):
        resolve_role("cc", "extreme")
    with pytest.raises(ValueError):
        resolve_role("judge")
