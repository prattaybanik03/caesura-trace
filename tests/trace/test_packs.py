"""Packs: loading, the policy version, and a pack added with no core change."""

from __future__ import annotations

import re

import pytest
from pydantic import ValidationError

from caesura_trace.core.models import Finding, ReceiptEntry
from caesura_trace.core.packs import Pack, check_packs, kind_order, policy_version
from caesura_trace.packs import AU, COMMON, DEFAULT_PACKS

# Pinned here, apart from the code: receipts record the policy version.
GRAMMAR = re.compile(r"^trace-[0-9]+\.[0-9]+(\+[A-Z][A-Z0-9]*-[0-9]+)+$")

# A pack declared in this test file only: nothing under src/ knows it.
ZZ = Pack(name="ZZ", version=1, kinds=("ZZ_TEST",))


def test_default_policy_version() -> None:
    version = policy_version(DEFAULT_PACKS)
    assert version == "trace-0.1+AU-1+COMMON-1"
    assert GRAMMAR.fullmatch(version)


def test_default_packs_are_sorted_and_ordered() -> None:
    assert DEFAULT_PACKS == (AU, COMMON)
    assert kind_order(DEFAULT_PACKS) == (*AU.kinds, *COMMON.kinds)
    assert kind_order((COMMON, AU)) == kind_order((AU, COMMON))


def test_a_test_pack_loads_with_no_core_change() -> None:
    packs = check_packs((*DEFAULT_PACKS, ZZ))
    version = policy_version(packs)
    assert version == "trace-0.1+AU-1+COMMON-1+ZZ-1"
    assert GRAMMAR.fullmatch(version)
    assert kind_order(packs)[-1] == "ZZ_TEST"
    found = Finding(kind="ZZ_TEST", start=0, end=4, basis="format", recognizer="zz")
    assert found.kind == "ZZ_TEST"
    entry = ReceiptEntry(
        format_version=1,
        seq=0,
        run_id="d" * 32,
        timestamp="2026-01-01T00:00:00Z",
        policy_version=version,
        command="scan",
        counts={"ZZ_TEST": 1},
        prev_hash="0" * 64,
        entry_hash="e" * 64,
    )
    assert entry.counts == {"ZZ_TEST": 1}


def test_policy_version_follows_pack_versions() -> None:
    later = Pack(name="ZZ", version=12, kinds=("ZZ_TEST",))
    version = policy_version((later, *DEFAULT_PACKS))
    assert version == "trace-0.1+AU-1+COMMON-1+ZZ-12"
    assert GRAMMAR.fullmatch(version)


@pytest.mark.parametrize(
    ("packs", "message"),
    [
        ((Pack(name="ZZ", version=1, kinds=("ZZ_A", "ZZ_A")),), "ZZ_A is declared"),
        (
            (Pack(name="ZZ", version=1, prefixed=False, kinds=("EMAIL",)), COMMON),
            "EMAIL is declared",
        ),
        ((ZZ, Pack(name="ZZ", version=2, kinds=("ZZ_B",))), "ZZ is loaded twice"),
        ((Pack(name="ZZ", version=1, kinds=("YY_TEST",)),), "lacks its prefix"),
        ((Pack(name="ZZ", version=1, kinds=("ZZTEST",)),), "lacks its prefix"),
    ],
    ids=[
        "key-twice-in-a-pack",
        "key-in-two-packs",
        "pack-name-twice",
        "key-without-prefix",
        "key-without-underscore",
    ],
)
def test_check_packs_refuses(packs: tuple[Pack, ...], message: str) -> None:
    with pytest.raises(ValueError, match=message):
        check_packs(packs)


def test_an_unprefixed_pack_needs_no_prefix() -> None:
    shared = Pack(name="ZZ", version=1, prefixed=False, kinds=("FAX",))
    assert check_packs((shared,)) == (shared,)


@pytest.mark.parametrize(
    "changes",
    [{"name": "au"}, {"name": "1AU"}, {"name": "A" * 13}, {"version": 0}],
    ids=["lower-name", "leading-digit", "long-name", "version-zero"],
)
def test_a_bad_pack_is_refused(changes: dict[str, object]) -> None:
    fields: dict[str, object] = {"name": "ZZ", "version": 1, "kinds": ("ZZ_TEST",)}
    with pytest.raises(ValidationError):
        Pack.model_validate(fields | changes)
