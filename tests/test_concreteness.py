"""Convergence stays anchored to the question; divergence stays free."""
from unittest.mock import patch

import convergent_critic
import grounding


def test_critic_sees_the_question():
    with patch.object(convergent_critic, "get_knot_count", return_value=0):
        prompt = convergent_critic.build_user_prompt(
            [{"id": "a", "content": "x"}], {"anchor_topic": "Should we ship weekly?"})
    assert prompt.startswith("## QUESTION\nShould we ship weekly?")


def test_critic_prompt_translates_instead_of_rejecting():
    p = convergent_critic.load_prompt()
    assert "Distance from your own framing is NOT a reason to drop" in p
    assert "We don't yet know how <M> maps to" in p
    assert '"translations"' in p


def test_accounting_counts_every_artifact():
    arts = [{"id": i} for i in ("a", "b", "c", "d", "e")]
    result = {"translations": [
        {"id": "a", "outcome": "model"},
        {"id": "b", "outcome": "model"},
        {"id": "c", "outcome": "knot"},
        {"id": "d", "outcome": "dropped", "reason": "duplicate of a"},
        {"id": "zz", "outcome": "model"},  # unknown id ignored
    ]}
    acc = convergent_critic.account(arts, result)
    assert acc == {"in": 5, "translated": 2, "unmerged": 0, "knots": 1, "dropped": 1,
                   "unaccounted": 1, "pending_merged": 0, "drop_rate": 0.4,
                   "drop_reasons": ["duplicate of a"]}


def test_accounting_without_translations_is_all_unaccounted():
    acc = convergent_critic.account([{"id": "a"}, {"id": "b"}], {})
    assert acc["unaccounted"] == 2 and acc["drop_rate"] == 1.0


def test_every_grounding_mode_translates_first():
    for mode in grounding.GROUNDING_MODES:
        assert "TRANSLATE FIRST" in grounding.load_prompt(mode)


def test_generator_prompt_not_anchored():
    import divergent_generator
    p = divergent_generator.load_prompt()
    assert "TRANSLATE FIRST" not in p and "translations" not in p
