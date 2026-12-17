"""Replace findings with local tokens and restore their original spellings."""

from __future__ import annotations

import re
from collections.abc import Collection, Iterator, Sequence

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
# A token as a reply may write it back: in any letter case, and with a
# backslash before any bracket or "_" (Markdown escapes). Its exact form is
# found by dropping the backslashes and upper-casing. Every repeat is bounded,
# so the search stays linear in the text; a longer match is no token anyway.
_WRITTEN_TOKEN = re.compile(
    r"\\?\[[A-Za-z](?:[A-Za-z0-9]|\\?_){0,60}"
    r"\\?_[0-9]{1,60}\\?_[A-Za-z2-7]{6}\\?\]"
)
# How much white space a broken token may hold between the characters of its
# tag, and before the tag after the "_" or digit that comes ahead of it. A "-"
# or "." straight before the tag (a reply's other separator) counts too.
_GAP = 8
_BEFORE_TAG = re.compile(rf"(?:[_0-9][\s\\]{{0,{_GAP}}}|[-.])\Z")


class TokenCollision(ValueError):
    """The input contains a token. The error names its line."""


class TokenMismatch(ValueError):
    """The text holds tokens another redaction made. The error gives a count."""


def _token_matches(text: str) -> Iterator[re.Match[str]]:
    for match in _TOKEN.finditer(text):
        if match.end() - match.start() <= TOKEN_MAX_LENGTH:
            yield match


def _collision(text: str, tag: str, kinds: Collection[str]) -> int | None:
    """Where the first token rehydrate would read in the text starts, if any.

    That is an exact token, or one in another letter case or with Markdown
    escapes whose kind is one of the given kinds or whose tag is the new one.
    Rehydrate would refuse it or restore it, so the reply could not be
    restored as written.
    """
    exact = next(_token_matches(text), None)
    first = None if exact is None else exact.start()
    for start, _, token in token_spans(text):
        if first is not None and start >= first:
            break
        kind, _, token_tag = token_parts(token)
        if kind in kinds or token_tag == tag:
            return start
    return first


def redact(
    text: str, findings: Sequence[Finding], tag: str, kinds: Collection[str] = ()
) -> Redaction:
    """Replace sorted, disjoint spans with tokens numbered per kind.

    The caller draws the tag, so the core stays free of randomness. Refuses
    text that already holds a token, exact or rewritten, that rehydrate
    with the same kinds would read (see _collision): the error names its line.
    """
    collision = _collision(text, tag, kinds)
    if collision is not None:
        line = text.count("\n", 0, collision) + 1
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


def token_spans(text: str) -> Iterator[tuple[int, int, str]]:
    """Each token in the text as (start, end, exact form), in order.

    The text between start and end is the exact form, or the same token in
    another letter case or with Markdown escapes. A backslash before an
    otherwise exact token is left out of its span.
    """
    for match in _WRITTEN_TOKEN.finditer(text):
        start, written = match.start(), match[0]
        if written[0] == "\\" and _TOKEN.fullmatch(written, 1):
            start, written = start + 1, written[1:]
        token = written.replace("\\", "").upper()
        if len(token) <= TOKEN_MAX_LENGTH:
            yield start, match.end(), token


def _tag_text(tag: str) -> re.Pattern[str]:
    """The tag in any letter case, with a little white space between characters."""
    chars = (f"[{c}{c.lower()}]" if c.isalpha() else c for c in tag)
    return re.compile(rf"\s{{0,{_GAP}}}".join(chars))


def _broken_tokens(text: str, tag: re.Pattern[str], start: int, end: int) -> int:
    """Count the tag between start and end after a "_", a digit, "-" or ".".

    That is what is left of a token changed in a way rehydrate does not guess
    at. The tag alone, as an ordinary word, is not counted.
    """
    return sum(
        _BEFORE_TAG.search(text, max(0, found.start() - _GAP - 1), found.start())
        is not None
        for found in tag.finditer(text, start, end)
    )


def rehydrate(
    text: str, token_map: TokenMap, kinds: Collection[str] = ()
) -> Rehydration:
    """Restore mapped tokens and report unknown occurrences, including zero.

    A token of this map written in another letter case or with Markdown
    escapes is restored too, and counted apart. Other text that holds the
    map's tag after a "_" or a digit (a token changed some other way) is left
    as written and counted.

    Refuses text that holds any exact token with another tag: it came from a
    different redaction, and this map cannot speak for it. A rewritten one
    with another tag is refused only when its kind is one of the given kinds
    or the map's own. Otherwise it is ordinary bracketed text, such as
    "[row_1_column]", that redact accepted, and it is left as written.
    """
    known = {token_parts(token)[0] for token in token_map.tokens}.union(kinds)
    spans = [
        (start, end, token)
        for start, end, token in token_spans(text)
        if text[start:end] == token
        or token_parts(token)[2] == token_map.tag
        or token_parts(token)[0] in known
    ]
    foreign = sum(token_parts(token)[2] != token_map.tag for _, _, token in spans)
    if foreign:
        verb = "is" if foreign == 1 else "are"
        noun = "token" if foreign == 1 else "tokens"
        raise TokenMismatch(f"{foreign} {noun} {verb} from another redaction")
    tag = _tag_text(token_map.tag)
    parts: list[str] = []
    unknown: list[str] = []
    restored = rewritten = not_restored = 0
    cursor = 0
    for start, end, token in spans:
        written = text[start:end]
        not_restored += _broken_tokens(text, tag, cursor, start)
        number = token_parts(token)[1]
        original = None if number == 0 else token_map.tokens.get(token)
        if original is None:
            if written == token:
                unknown.append(token)
            else:
                not_restored += 1
            original = written
        else:
            restored += 1
            rewritten += written != token
        parts.extend((text[cursor:start], original))
        cursor = end
    parts.append(text[cursor:])
    not_restored += _broken_tokens(text, tag, cursor, len(text))
    return Rehydration(
        text="".join(parts),
        restored=restored,
        unknown_tokens=tuple(unknown),
        rewritten=rewritten,
        not_restored=not_restored,
    )
