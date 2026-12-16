"""The folded view of a text and its offsets back to the original."""

import sys
import unicodedata

from hypothesis import given
from hypothesis import strategies as st

from caesura_trace.core.fold import DASHES, SPACES, ZERO_WIDTH, FoldedText


def expected(char: str) -> str:
    if char in ZERO_WIDTH:
        return ""
    if char in DASHES:
        return "-"
    if char in SPACES:
        return " "
    return str(unicodedata.decimal(char, char))


def test_every_character_folds_as_stated() -> None:
    chars = [
        chr(code)
        for code in range(sys.maxunicode + 1)
        if not 0xD800 <= code <= 0xDFFF  # surrogates are not text
    ]
    assert FoldedText("".join(chars)).text == "".join(map(expected, chars))


def test_a_text_with_nothing_to_fold_is_used_as_it_is() -> None:
    text = "plain text, caf\u00e9 \U0001f642 - 0-9"
    assert FoldedText(text).text is text


TEXT = st.text(
    st.sampled_from(
        "a1-. \n\u00e9\U0001f642\uff11\U0001d7ce\u0663"
        + DASHES[:3]
        + SPACES[:3]
        + ZERO_WIDTH
    )
)


@given(text=TEXT, data=st.data())
def test_a_folded_span_maps_to_the_original_characters(
    text: str, data: st.DataObject
) -> None:
    folded = FoldedText(text)
    size = len(folded.text)
    if not size:
        assert not text.strip(ZERO_WIDTH)
        return
    start = data.draw(st.integers(0, size - 1))
    end = data.draw(st.integers(start + 1, size))
    original = folded.to_original(start, end)
    piece = text[original[0] : original[1]]
    assert FoldedText(piece).text == folded.text[start:end]
    assert piece[0] not in ZERO_WIDTH
    assert piece[-1] not in ZERO_WIDTH
    assert folded.to_folded(*original) == (start, end)


@given(text=TEXT, data=st.data())
def test_an_original_span_maps_to_its_folded_characters(
    text: str, data: st.DataObject
) -> None:
    start = data.draw(st.integers(0, len(text)))
    end = data.draw(st.integers(start, len(text)))
    folded = FoldedText(text)
    at = folded.to_folded(start, end)
    assert folded.text[at[0] : at[1]] == FoldedText(text[start:end]).text
