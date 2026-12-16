"""Numbers in file and folder names are read with the recognizers' checks.

SYNTHETIC: every value is computed from a seed by the makers in
test_checksums, never typed. Test IDs name the kind and the written form,
never a value.
"""

from __future__ import annotations

import random
from collections.abc import Callable
from pathlib import Path

import pytest

from caesura_trace.adapters import folders
from caesura_trace.adapters.folders import scan_folder
from caesura_trace.core.recognizers import CHECKSUMS
from tests.trace.test_checksums import (
    make_abn,
    make_acn,
    make_ihi,
    make_medicare,
    make_tfn,
    make_tfn8,
)

# One maker per length of each kind the recognizers check by checksum.
MAKERS: dict[str, tuple[str, Callable[[random.Random], str]]] = {
    "abn": ("AU_ABN", make_abn),
    "acn": ("AU_ACN", make_acn),
    "ihi": ("AU_IHI", make_ihi),
    "medicare": ("AU_MEDICARE", make_medicare),
    "tfn-9": ("AU_TFN", make_tfn),
    "tfn-8": ("AU_TFN", make_tfn8),
}


def _script(zero: int) -> Callable[[str], str]:
    return lambda value: "".join(chr(zero + int(digit)) for digit in value)


# Forms the scanner reads in text: a name is read the same way.
WRITTEN: dict[str, Callable[[str], str]] = {
    "ascii": lambda value: value,
    "fullwidth": _script(0xFF10),
    "arabic-indic": _script(0x0660),
    "zero-width": "\u200b".join,
    "word-joiner": "\u2060".join,
}


def own_value(maker: str, seed: int) -> tuple[str, str]:
    """A generated value whose only passing check is its own kind's."""
    kind, make = MAKERS[maker]
    rng = random.Random(seed)
    while True:
        value = make(rng)
        if [name for name, valid in CHECKSUMS.items() if valid(value)] == [kind]:
            return kind, value


def test_every_kind_checked_by_checksum_has_a_maker() -> None:
    assert {kind for kind, _ in MAKERS.values()} == set(CHECKSUMS)


@pytest.mark.parametrize("form", sorted(WRITTEN))
@pytest.mark.parametrize("maker", sorted(MAKERS))
def test_a_checksum_valid_number_in_a_name_is_masked_however_written(
    tmp_path: Path, maker: str, form: str
) -> None:
    kind, value = own_value(maker, 61)
    written = WRITTEN[form](value)
    (tmp_path / f"{written}.txt").write_text("clean", encoding="utf-8")
    (tmp_path / f"x{written}").mkdir()
    (tmp_path / f"x{written}" / "note.txt").write_text("clean", encoding="utf-8")
    report = scan_folder(tmp_path)
    assert len(report.files) == 2
    for number, item in enumerate(report.files, start=1):
        assert item.path.startswith(f"file {number} (its name ")
        if "may hold" in item.path:
            assert folders.with_article(kind) in item.path
    dumped = report.model_dump_json() + repr(report)
    assert value not in dumped
    assert written not in dumped
