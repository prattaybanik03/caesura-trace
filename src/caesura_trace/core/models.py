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

# The shapes of the fields that are not values. A field with a pattern cannot
# carry a found value by mistake: the model refuses it at the boundary.
RecognizerName = Annotated[
    str, StringConstraints(pattern=r"^[a-z][a-z0-9_]*$", max_length=32)
]
# "[AU_TFN_1]": a kind key, "_", a number, in brackets. Code that finds tokens
# in text (rehydrate) uses TOKEN_BODY with TOKEN_MAX_LENGTH, so it never finds
# a token the model would refuse.
TOKEN_BODY = r"\[[A-Z][A-Z0-9_]*_[0-9]+\]"  # unanchored: for finding tokens in text
TOKEN_PATTERN = rf"^{TOKEN_BODY}$"  # anchored: for checking one token
TOKEN_MAX_LENGTH = 60
Token = Annotated[
    str, StringConstraints(pattern=TOKEN_PATTERN, max_length=TOKEN_MAX_LENGTH)
]
RunId = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{32}$")]
Sha256Hex = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]
UtcTimestamp = Annotated[
    str,
    StringConstraints(
        pattern=r"^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(\.[0-9]{1,6})?Z$"
    ),
]
PolicyVersion = Annotated[  # the grammar in core/packs.py
    str,
    StringConstraints(
        pattern=r"^trace-[0-9]+\.[0-9]+(\+[A-Z][A-Z0-9]*-[0-9]+)+$", max_length=200
    ),
]
Count = Annotated[int, Field(ge=1)]
# What VerifyResult.unknown may name: a key, a command, or one of two fields.
UnknownName = KindKey | CommandName | Literal["sig", "format_version"]


class Frozen(BaseModel):
    # A rejected input may be a value: an error message never repeats it.
    model_config = ConfigDict(frozen=True, extra="forbid", hide_input_in_errors=True)


class Finding(Frozen):
    kind: KindKey
    start: int = Field(ge=0)  # index into the decoded str, inclusive
    end: int = Field(gt=0)  # exclusive, and after start
    basis: Basis
    recognizer: RecognizerName  # e.g. "tfn"
    # No value field, on purpose: a caller slices the text it already holds.

    @model_validator(mode="after")
    def _end_after_start(self) -> Finding:
        if self.end <= self.start:
            raise ValueError("end must be greater than start")
        return self


class ScanResult(Frozen):
    findings: tuple[Finding, ...]  # sorted by start, none overlapping
    counts: dict[KindKey, Count]  # only kinds found, each above zero


class TokenMap(Frozen):
    # "[AU_TFN_1]" -> the original exactly as written. Holds raw values.
    tokens: dict[Token, str] = Field(repr=False)


class Redaction(Frozen):
    text: str = Field(repr=False)  # still holds whatever the scan missed
    token_map: TokenMap


class Rehydration(Frozen):
    text: str = Field(repr=False)  # holds the restored values
    restored: int = Field(ge=0)  # tokens replaced
    unknown_tokens: tuple[Token, ...]  # token-shaped strings not in the map, left as is


class ReceiptEntry(Frozen):
    """One line of the receipt file (JSON Lines).

    Strict: a line is read as written, so "1" is not an int and true is not 1.
    """

    model_config = ConfigDict(strict=True)

    format_version: int = Field(ge=1)  # RECEIPT_FORMAT_VERSION when written here
    seq: int = Field(ge=0)
    run_id: RunId  # 32 lowercase hex, made by the CLI
    timestamp: UtcTimestamp  # ISO-8601 UTC ending "Z", from ClockPort
    policy_version: PolicyVersion
    command: CommandName  # open set; KNOWN_COMMANDS are the ones this build writes
    counts: dict[KindKey, Count]  # pack-namespaced string keys
    prev_hash: Sha256Hex  # 64 zeros when seq is 0
    entry_hash: Sha256Hex  # SHA-256 of the canonical JSON of every other field but sig
    # Reserved for a later signature over entry_hash: always null for now, and
    # outside the hash input.
    sig: Annotated[str, StringConstraints(min_length=1)] | None = None


class VerifyResult(Frozen):
    model_config = ConfigDict(strict=True)

    ok: bool  # the chain is intact: every hash, canonical form and link holds
    entries: int = Field(ge=0)
    first_bad_line: Annotated[int, Field(ge=1)] | None  # 1-based
    # Names the line and the field, never a value.
    reason: Annotated[str, StringConstraints(max_length=200)] | None
    # What this build does not know, read only after the chain checks: a kind
    # key, a command name, a format_version above 1, or "sig" when not null.
    # Each is a well-formed key or field name, never a value.
    unknown: tuple[UnknownName, ...] = ()
