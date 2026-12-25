# tests/test_attacks.py — Adversary models and the protocol's defences.
# Purpose: Verifies each attack does what it claims and that the cryptographic design
#          detects tampering and forgery and (with real CP-ABE) resists insiders.
# Dependencies: pytest
# Usage: pytest tests/test_attacks.py -v

"""Tests for simulator.attacks and its integration in the engine."""

from __future__ import annotations

from collections import Counter
from pathlib import Path
from typing import Any
from unittest import mock

import pytest

from dtn_crypto.bundle import SecureBundle
from simulator.attacks import ATTACKS, assign_attackers
from simulator.engine import SimulationEngine
from tests.test_simulator import _plan_engine

# node-0 -> node-1 -> node-2: every 0<->2 bundle must be relayed by node-1.
CHAIN = [
    {"node_a": a, "node_b": b, "start": 100 * k + s, "end": 100 * k + s + 45}
    for k in range(6)
    for a, b, s in (("node-0", "node-1", 5), ("node-1", "node-2", 55))
]


def run(tmp_path: Path, attackers: dict[str, str] | None = None, **kwargs: Any) -> SimulationEngine:
    engine = _plan_engine(tmp_path, CHAIN, message_rate=15.0, attackers=attackers, **kwargs)
    engine.run()
    return engine


def stats(engine: SimulationEngine) -> dict[str, int]:
    return dict(engine._metrics.attack_stats)


def delivered_ids(engine: SimulationEngine) -> set[str]:
    return {e["bundle_id"] for e in engine.get_event_log() if e["type"] == "BUNDLE_DELIVER"}


# --- assignment -------------------------------------------------------------


def test_assign_attackers_is_reproducible_and_sized() -> None:
    a = assign_attackers(20, "tamper", 0.25, seed=3)
    assert a == assign_attackers(20, "tamper", 0.25, seed=3)
    assert len(a) == 5 and set(a.values()) == {"tamper"}
    assert a != assign_attackers(20, "tamper", 0.25, seed=4)
    assert len(assign_attackers(20, "tamper", 0.001, seed=3)) == 1  # at least one
    assert assign_attackers(20, "tamper", 0.0, seed=3) == {}


@pytest.mark.parametrize(("attack", "fraction"), [("nope", 0.2), ("tamper", 1.5), ("tamper", -0.1)])
def test_assign_attackers_validates(attack: str, fraction: float) -> None:
    with pytest.raises(ValueError):
        assign_attackers(10, attack, fraction, seed=1)


def test_engine_rejects_unknown_attack(tmp_path: Path) -> None:
    with pytest.raises(ValueError):
        _plan_engine(tmp_path, CHAIN, attackers={"node-1": "nope"})


def test_honest_runs_report_no_attacks(tmp_path: Path) -> None:
    engine = run(tmp_path)
    assert stats(engine) == {} and engine._metrics.compute_metrics().attacks == {}


# --- availability: blackhole ------------------------------------------------


def test_blackhole_destroys_relayed_traffic(tmp_path: Path) -> None:
    honest = run(tmp_path / "honest")
    attacked = run(tmp_path / "attacked", {"node-1": "blackhole"})
    assert stats(attacked)["blackhole"] > 0
    relayed = {  # bundles between node-0 and node-2 can only travel via node-1
        bid
        for bid, d in honest.get_bundle_details().items()
        if {d["source"], d["destination"]} == {"node-0", "node-2"} and d["delivered"]
    }
    assert relayed, "the honest chain must deliver relayed bundles"
    assert not relayed & delivered_ids(attacked)
    # Traffic that needs no relay still gets through.
    direct = {
        bid
        for bid, d in attacked.get_bundle_details().items()
        if "node-1" in (d["source"], d["destination"]) and d["delivered"]
    }
    assert direct


# --- integrity: tamper ------------------------------------------------------


def test_tampering_is_always_detected(tmp_path: Path) -> None:
    engine = run(tmp_path, {"node-1": "tamper"})
    s = stats(engine)
    assert s["tamper"] > 0 and s["tampered_bundles"] > 0
    assert s.get("tamper_detected", 0) > 0
    assert s.get("tamper_undetected", 0) == 0, "a modified bundle was delivered"
    assert s.get("auth_false_positive", 0) == 0
    details = engine.get_bundle_details()
    for bid in delivered_ids(engine):  # nothing relayed through the attacker was delivered
        assert "node-1" in (details[bid]["source"], details[bid]["destination"])


def test_every_tamper_kind_is_detected(tmp_path: Path) -> None:
    import random

    from simulator.attacks import tamper_bundle
    from simulator.models import SimBundle

    kinds = set()
    for seed in range(40):
        engine = _plan_engine(
            tmp_path / str(seed), CHAIN, attackers={"node-1": "tamper"}, seed=seed
        )
        engine.run()
        kinds |= {
            e["event_data"]["how"] for e in engine.get_event_log() if e["type"] == "ATTACK_TAMPER"
        }
        s = stats(engine)
        assert s.get("tamper_undetected", 0) == 0 and s.get("auth_false_positive", 0) == 0
        if kinds >= {"ciphertext", "ttl", "destination"}:
            break
    assert kinds == {"ciphertext", "ttl", "destination"}
    # tamper_bundle never mutates a shared ciphertext dict in place.
    bundle = SimBundle(bundle_id="x", destination="d", encrypted_payload={"ciphertext": "QUJD"})
    original = bundle.encrypted_payload
    for s_ in range(20):
        copy_ = SimBundle(bundle_id="x", destination="d", encrypted_payload=original, ttl=5)
        tamper_bundle(copy_, random.Random(s_), "evil", ["evil", "d", "z"])
    assert original == {"ciphertext": "QUJD"}


def test_a_genuine_copy_still_arrives_after_a_bad_one_is_discarded(tmp_path: Path) -> None:
    """The destination drops the bad copy instead of marking the bundle as received."""
    engine = run(tmp_path, {"node-1": "tamper"})
    for node in engine.nodes.values():
        assert not any(b.tampered_by for b in node.buffer if b.destination == node.node_id)


# --- authenticity: forge ----------------------------------------------------


def test_forged_bundles_are_rejected(tmp_path: Path) -> None:
    engine = run(tmp_path, {"node-1": "forge"})
    s = stats(engine)
    assert s["forge"] > 0 and s.get("forged_detected", 0) > 0
    assert s.get("forged_accepted", 0) == 0
    assert s.get("auth_false_positive", 0) == 0
    forged_ids = engine._attack_bundles
    assert forged_ids and not forged_ids & delivered_ids(engine)
    # Forgeries are not legitimate traffic and must not distort the workload metrics.
    assert engine._metrics.compute_metrics().total_bundles == len(engine._all_bundles)
    assert not forged_ids & set(engine._all_bundles)


def test_forgery_succeeds_without_signature_verification(tmp_path: Path) -> None:
    """Control experiment: the signature check is what stops forgery."""
    with mock.patch.object(SecureBundle, "verify_signature", lambda self, key: True):
        engine = run(tmp_path, {"node-1": "forge"})
    assert stats(engine).get("forged_accepted", 0) > 0


# --- confidentiality: insider ----------------------------------------------


def insider_engine(tmp_path: Path, backend: str) -> SimulationEngine:
    config_params = {"max_hop_count": 8}
    engine = _plan_engine(
        tmp_path,
        CHAIN,
        attackers={"node-2": "insider"},
        cpabe_backend=backend,
        params=config_params,
    )
    # Nobody satisfies the policy, so every bundle addressed to node-2 is denied to it.
    engine._config["default_policy"] = "role:admin"
    engine._config["node_attributes"] = {"x": ["role:node"]}
    return engine


def test_insider_breaks_the_simulated_backend(tmp_path: Path) -> None:
    engine = insider_engine(tmp_path, "simulated")
    engine.run()
    s = stats(engine)
    assert s["insider_attempts"] > 0
    assert s["breach"] == s["insider_attempts"], "every denied bundle is readable by the insider"


def test_insider_cannot_break_real_cpabe(tmp_path: Path) -> None:
    pytest.importorskip("py_ecc")
    engine = insider_engine(tmp_path, "bsw07")
    engine.run()
    s = stats(engine)
    assert s["insider_attempts"] > 0
    assert s.get("breach", 0) == 0


# --- plumbing --------------------------------------------------------------


def test_attack_runs_are_reproducible(tmp_path: Path) -> None:
    a = stats(run(tmp_path / "a", {"node-1": "tamper"}))
    b = stats(run(tmp_path / "b", {"node-1": "tamper"}))
    assert a == b


def test_convenience_arguments_assign_attackers(tmp_path: Path) -> None:
    engine = _plan_engine(tmp_path, CHAIN, attack="blackhole", attacker_fraction=0.34)
    assert set(engine._attackers.values()) == {"blackhole"} and len(engine._attackers) == 1


def test_attack_names_are_documented() -> None:
    import simulator.attacks as module

    assert all(name in (module.__doc__ or "") for name in ATTACKS)


def test_api_reports_attack_metrics() -> None:
    from fastapi.testclient import TestClient

    from api.app import app

    client = TestClient(app)
    ok = client.post(
        "/simulate",
        json={
            "nodes": 6,
            "duration": 900,
            "message_rate": 3,
            "attack": "forge",
            "attacker_fraction": 0.4,
        },
    )
    assert ok.status_code == 200 and "attacks" in ok.json()["metrics"]
    assert client.post("/simulate", json={"attack": "nuke"}).status_code == 422
    assert (
        client.post("/simulate", json={"attack": "tamper", "attacker_fraction": 0.9}).status_code
        == 422
    )


def test_batch_reports_attack_columns(tmp_path: Path) -> None:
    from simulator.batch import format_batch_table, run_batch, summarize_batch

    results = run_batch(
        ["epidemic"], "disaster", [1, 2], nodes=8, duration=900, message_rate=3, attack="forge"
    )
    table = format_batch_table(summarize_batch(results), 2)
    assert "forged_detected" in table
    clean = run_batch(["epidemic"], "disaster", [1], nodes=5, duration=300)
    assert "forged" not in format_batch_table(summarize_batch(clean), 1)


def test_cli_attack_flag(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    from run_simulation import main

    code = main(
        [
            "--nodes",
            "8",
            "--duration",
            "900",
            "--message-rate",
            "3",
            "--attack",
            "forge",
            "--output",
            str(tmp_path),
        ]
    )
    assert code == 0 and "Attack activity" in capsys.readouterr().out


# --- no ping-pong: rejected / swallowed bundles are not re-offered forever --------------------


def transfer_counts(engine: SimulationEngine) -> Counter[tuple[str, str, str]]:
    return Counter(
        (e["node_from"], e["node_to"], e["bundle_id"])
        for e in engine.get_event_log()
        if e["type"] == "BUNDLE_TRANSFER"
    )


@pytest.mark.parametrize("attack", ["forge", "tamper", "blackhole"])
def test_a_bundle_is_never_sent_over_the_same_link_twice(tmp_path: Path, attack: str) -> None:
    """Regression: a destination that discarded a bad copy used to be offered it again, endlessly."""
    plan = [{"node_a": "node-0", "node_b": "node-1", "start": 10, "end": 590}]
    plan += [{"node_a": "node-1", "node_b": "node-2", "start": 10, "end": 590}]
    engine = _plan_engine(tmp_path, plan, message_rate=12.0, attackers={"node-1": attack})
    engine.run()
    counts = transfer_counts(engine)
    assert counts and max(counts.values()) == 1
    assert len(engine.get_event_log()) < 2000, "event count exploded: bundles are being re-offered"


def test_refused_bundles_are_remembered_per_sender(tmp_path: Path) -> None:
    engine = run(tmp_path, {"node-1": "forge"})
    refused = {r for n in engine.nodes.values() for r in n.refuses}
    assert refused and all(bundle_id in engine._attack_bundles for bundle_id, _ in refused)


def test_a_bundle_naming_an_unknown_source_is_refused(tmp_path: Path) -> None:
    """Regression: with no source node to verify against, decryption used to go ahead unverified."""
    engine = run(tmp_path)
    bundle = next(b for b in engine._all_bundles.values() if b.encrypted_payload is not None)
    dest = engine.nodes[bundle.destination]
    assert engine._crypto.decrypt_bundle(bundle, dest, None) is None
    assert bundle.decrypt_failure == "authentication_fail"
