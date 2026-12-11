"""The shared data types: what a scan finds, a redaction, a receipt line.

No model here has a field that holds a found value, apart from ``TokenMap``,
which holds the originals by design and never shows them in its repr.
"""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

# A kind key is data, not an enum: the core declares no kind and no country.
# Packs declare the keys (core/packs.py). A country pack's keys start with its
# name and "_" (AU_TFN); a shared pack's keys have no prefix (EMAIL, DOB). The
# key is also the token prefix: [AU_TFN_1]. A released key is never renamed,
# removed or reused.
KindKey = Annotated[
    str, StringConstraints(pattern=r"^[A-Z][A-Z0-9]*(_[A-Z0-9]+)*$", max_length=40)
]

# The command set is open: a newer receipt's command is unknown, not invalid.
CommandName = Annotated[
    str, StringConstraints(pattern=r"^[a-z][a-z0-9-]*$", max_length=32)
]
KNOWN_COMMANDS: frozenset[str] = frozenset({"scan", "redact", "rehydrate", "demo"})
RECEIPT_FORMAT_VERSION = 1  # the receipt format this build writes and fully reads

Basis = Literal["checksum", "label", "format"]  # how it was recognised, strongest first


class Frozen(BaseModel):
    # A rejected input may be a value: an error message never repeats it.
    model_config = ConfigDict(frozen=True, extra="forbid", hide_input_in_errors=True)


class Finding(Frozen):
    kind: KindKey
    start: int = Field(ge=0)  # index into the decoded str, inclusive
    end: int = Field(gt=0)  # exclusive, and after start
    basis: Basis
    recognizer: str  # e.g. "tfn"
    # No value field, on purpose: a caller slices the text it already holds.

    @model_validator(mode="after")
    def _end_after_start(self) -> Finding:
        if self.end <= self.start:
            raise ValueError("end must be greater than start")
        return self


class ScanResult(Frozen):
    findings: tuple[Finding, ...]  # sorted by start, none overlapping
    counts: dict[KindKey, int]  # only kinds found, each above zero


class TokenMap(Frozen):
    # "[AU_TFN_1]" -> the original exactly as written. Holds raw values.
    tokens: dict[str, str] = Field(repr=False)


class Redaction(Frozen):
    text: str
    token_map: TokenMap


class Rehydration(Frozen):
    text: str = Field(repr=False)  # holds the restored values
    restored: int  # tokens replaced
    unknown_tokens: tuple[str, ...]  # token-shaped strings not in the map, left as is


class ReceiptEntry(Frozen):
    """One line of the receipt file (JSON Lines)."""

    format_version: int = Field(ge=1)  # RECEIPT_FORMAT_VERSION when written here
    seq: int = Field(ge=0)
    run_id: str  # 32 lowercase hex, made by the CLI
    timestamp: str  # ISO-8601 UTC ending "Z", from ClockPort
    policy_version: str  # the grammar in core/packs.py
    command: CommandName  # open set; KNOWN_COMMANDS are the ones this build writes
    counts: dict[KindKey, int]  # pack-namespaced string keys
    prev_hash: str  # 64 lowercase hex; 64 zeros when seq is 0
    entry_hash: str  # SHA-256 of the canonical JSON of every other field but sig
    # Reserved for a later signature over entry_hash: always null for now, and
    # outside the hash input.
    sig: str | None = None


class VerifyResult(Frozen):
    ok: bool  # the chain is intact: every hash, canonical form and link holds
    entries: int
    first_bad_line: int | None  # 1-based
    reason: str | None  # names the line and the field, never a value
    # What this build does not know, read only after the chain checks: a kind
    # key, a command name, a format_version above 1, or "sig" when not null.
    # Each is a well-formed key or field name, never a value.
    unknown: tuple[str, ...] = ()
