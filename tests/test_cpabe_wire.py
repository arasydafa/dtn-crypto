"""Compact binary encoding of the CP-ABE ciphertext."""

from __future__ import annotations

import json

import pytest

from dtn_crypto.cpabe import CPABECiphertext, CPABEService, Policy


@pytest.fixture(scope="module")
def ct() -> CPABECiphertext:
    svc = CPABEService()
    _, pp = svc.setup()
    return svc.encrypt(b"x" * 38, pp, Policy("role:doctor AND dept:er"))


def test_roundtrip(ct: CPABECiphertext) -> None:
    back = CPABECiphertext.from_bytes(ct.to_bytes())
    assert back.to_dict() == ct.to_dict()


def test_smaller_than_json(ct: CPABECiphertext) -> None:
    assert len(ct.to_bytes()) < len(json.dumps(ct.to_dict()).encode()) * 0.8


def test_legacy_json_still_parses(ct: CPABECiphertext) -> None:
    legacy = json.dumps(ct.to_dict()).encode()
    assert CPABECiphertext.from_bytes(legacy).to_dict() == ct.to_dict()


@pytest.mark.parametrize("cut", [1, 5, 20, -1])
def test_truncated_rejected(ct: CPABECiphertext, cut: int) -> None:
    with pytest.raises(ValueError):
        CPABECiphertext.from_bytes(ct.to_bytes()[:cut])


def test_trailing_and_unknown_version_rejected(ct: CPABECiphertext) -> None:
    with pytest.raises(ValueError):
        CPABECiphertext.from_bytes(ct.to_bytes() + b"\x00")
    with pytest.raises(ValueError):
        CPABECiphertext.from_bytes(b"\x09" + ct.to_bytes()[1:])
