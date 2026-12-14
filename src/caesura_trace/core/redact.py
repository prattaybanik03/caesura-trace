"""Replace findings with local tokens and restore their original spellings."""

from __future__ import annotations

import re
from collections.abc import Iterator, Sequence

from caesura_trace.core.models import (
    TOKEN_BODY,
    TOKEN_MAX_LENGTH,
    Finding,
    Redaction,
    Rehydration,
    TokenMap,
)

_TOKEN = re.compile(TOKEN_BODY)


class TokenCollision(ValueError):
    """The input contains a token. The error names its line."""


def _token_matches(text: str) -> Iterator[re.Match[str]]:
    for match in _TOKEN.finditer(text):
        if match.end() - match.start() <= TOKEN_MAX_LENGTH:
            yield match


def redact(text: str, findings: Sequence[Finding]) -> Redaction:
    """Replace sorted, disjoint spans with tokens numbered per kind."""
    collision = next(_token_matches(text), None)
    if collision is not None:
        line = text.count("\n", 0, collision.start()) + 1
        raise TokenCollision(f"Token collision on line {line}")

    counts: dict[str, int] = {}
    tokens_by_value: dict[tuple[str, str], str] = {}
    originals: dict[str, str] = {}
    parts: list[str] = []
    cursor = 0
    for index, finding in enumerate(findings):
        if finding.start < cursor or finding.end > len(text):
            raise ValueError(f"Invalid finding at index {index}")

        original = text[finding.start : finding.end]
        key = (finding.kind, original)
        token = tokens_by_value.get(key)
        if token is None:
            number = counts.get(finding.kind, 0) + 1
            counts[finding.kind] = number
            token = f"[{finding.kind}_{number}]"
            tokens_by_value[key] = token
            originals[token] = original
        parts.extend((text[cursor : finding.start], token))
        cursor = finding.end

    parts.append(text[cursor:])
    return Redaction(text="".join(parts), token_map=TokenMap(tokens=originals))


def rehydrate(text: str, token_map: TokenMap) -> Rehydration:
    """Restore mapped tokens and report unknown occurrences, including zero."""
    parts: list[str] = []
    unknown: list[str] = []
    restored = 0
    cursor = 0
    for match in _token_matches(text):
        token = match[0]
        original = None if token.endswith("_0]") else token_map.tokens.get(token)
        if original is None:
            unknown.append(token)
            original = token
        else:
            restored += 1
        parts.extend((text[cursor : match.start()], original))
        cursor = match.end()
    parts.append(text[cursor:])
    return Rehydration(
        text="".join(parts), restored=restored, unknown_tokens=tuple(unknown)
    )
