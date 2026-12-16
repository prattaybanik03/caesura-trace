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
    token_parts,
)

_TOKEN = re.compile(TOKEN_BODY)


class TokenCollision(ValueError):
    """The input contains a token. The error names its line."""


class TokenMismatch(ValueError):
    """The text holds tokens another redaction made. The error gives a count."""


def _token_matches(text: str) -> Iterator[re.Match[str]]:
    for match in _TOKEN.finditer(text):
        if match.end() - match.start() <= TOKEN_MAX_LENGTH:
            yield match


def redact(text: str, findings: Sequence[Finding], tag: str) -> Redaction:
    """Replace sorted, disjoint spans with tokens numbered per kind.

    The caller draws the tag, so the core stays free of randomness.
    """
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
            token = f"[{finding.kind}_{number}_{tag}]"
            tokens_by_value[key] = token
            originals[token] = original
        parts.extend((text[cursor : finding.start], token))
        cursor = finding.end

    parts.append(text[cursor:])
    token_map = TokenMap(tag=tag, tokens=originals)
    return Redaction(text="".join(parts), token_map=token_map)


def rehydrate(text: str, token_map: TokenMap) -> Rehydration:
    """Restore mapped tokens and report unknown occurrences, including zero.

    Refuses text that holds any token with another tag: it came from a
    different redaction, and this map cannot speak for it.
    """
    foreign = sum(
        token_parts(match[0])[2] != token_map.tag for match in _token_matches(text)
    )
    if foreign:
        verb = "is" if foreign == 1 else "are"
        noun = "token" if foreign == 1 else "tokens"
        raise TokenMismatch(f"{foreign} {noun} {verb} from another redaction")
    parts: list[str] = []
    unknown: list[str] = []
    restored = 0
    cursor = 0
    for match in _token_matches(text):
        token = match[0]
        number = token_parts(token)[1]
        original = None if number == 0 else token_map.tokens.get(token)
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
