# tests/test_policy_parsers.py — The two policy parsers must agree.
# Purpose: dtn_crypto has two independent policy evaluators (the simulated backend's
#          PolicyAttributeMatcher and the real BSW07 backend's access tree). A policy
#          that one accepts and the other reads differently would make the two backends
#          disagree about who may decrypt.
# Dependencies: pytest
# Usage: pytest tests/test_policy_parsers.py -v

"""Cross-checks of PolicyAttributeMatcher against the BSW07 access-tree parser."""

from __future__ import annotations

import random

import pytest

from dtn_crypto.cpabe import Policy, PolicyAttributeMatcher, PolicyParseError

pytest.importorskip("py_ecc")
from dtn_crypto.cpabe_bsw07 import _satisfied, parse_policy

ATTRS = [f"role:{x}" for x in ("a", "b", "c", "d")] + ["clearance:high", "type:field"]


def random_policy(rng: random.Random, depth: int = 0) -> str:
    if depth >= 3 or rng.random() < 0.3:
        return rng.choice(ATTRS)
    op = rng.choice([" AND ", " OR "])
    parts = [random_policy(rng, depth + 1) for _ in range(rng.randint(2, 3))]
    text = op.join(parts)
    return f"({text})" if rng.random() < 0.5 else text


def test_the_parsers_agree_on_random_policies_and_attribute_sets() -> None:
    rng = random.Random(1234)
    checked = 0
    for _ in range(400):
        policy = random_policy(rng)
        attrs = {a for a in ATTRS if rng.random() < 0.5}
        expected = PolicyAttributeMatcher.evaluate(Policy(policy), sorted(attrs))
        assert _satisfied(parse_policy(policy), attrs) is expected, (policy, sorted(attrs))
        checked += 1
    assert checked == 400


@pytest.mark.parametrize(
    "policy, attrs, expected",
    [
        ("role:a OR role:b AND role:c", {"role:a"}, True),  # AND binds tighter than OR
        ("role:a OR role:b AND role:c", {"role:b"}, False),
        ("(role:a OR role:b) AND role:c", {"role:b"}, False),
        ("(role:a OR role:b) AND role:c", {"role:b", "role:c"}, True),
        (
            "ROLE:A and Role:B",
            {"role:a", "role:b"},
            True,
        ),  # keywords and names are case-insensitive
        ("role:a", set(), False),
    ],
)
def test_precedence_and_case_are_the_same_in_both(
    policy: str, attrs: set[str], expected: bool
) -> None:
    assert PolicyAttributeMatcher.evaluate(Policy(policy), sorted(attrs)) is expected
    assert _satisfied(parse_policy(policy), attrs) is expected


@pytest.mark.parametrize(
    "policy",
    [
        "",
        "role:a AND",
        "(role:a",
        "role:a)",
        "role:a OR OR role:b",
        "role",
        "role:a role:b",
        "AND role:a",
    ],
)
def test_both_reject_malformed_policies(policy: str) -> None:
    with pytest.raises(PolicyParseError):
        PolicyAttributeMatcher.evaluate(Policy(policy), ["role:a"])
    with pytest.raises(PolicyParseError):
        parse_policy(policy)
