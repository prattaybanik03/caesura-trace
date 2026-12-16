"""SYNTHETIC: typed and pasted text in the window, driven without a display.

Every value comes from the seeded sample.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from caesura_trace.adapters.demo import demo_text
from caesura_trace.adapters.files import SafeError, map_data
from caesura_trace.ui.presenter import MAX_TEXT_BYTES, Presenter


def quiet(logs: list[str] | None = None) -> Presenter:
    return Presenter(log=(logs.append if logs is not None else lambda line: None))


def never(question: str) -> bool:
    pytest.fail("asked to replace a file that does not exist")


def pasted_and_redacted(logs: list[str] | None = None) -> Presenter:
    presenter = quiet(logs)
    presenter.use_text(demo_text(1))
    presenter.redact()
    return presenter


def test_typed_text_is_scanned_and_an_edit_clears_the_redaction() -> None:
    presenter = pasted_and_redacted()
    assert presenter.source_label == "Your text"
    assert presenter.summary().startswith("6 findings")
    assert presenter.result_kind == "redacted"

    assert presenter.text_edited() is not None
    assert str(presenter.result_kind) == "none"
    assert presenter.result_text == ""
    with pytest.raises(SafeError, match="redact the text before saving"):
        presenter.save_redacted(Path("out.txt"), Path("map.json"), never)
    assert presenter.text_edited() is None

    presenter.use_text(f"{demo_text(1)}More text.\n")
    assert presenter.source_text.endswith("More text.\n")
    assert len(presenter.findings) == 6
    assert presenter.result_text == ""


def test_new_text_replaces_a_restored_file_and_its_result(tmp_path: Path) -> None:
    out, mapping = tmp_path / "redacted.txt", tmp_path / "map.json"
    pasted_and_redacted().save_redacted(out, mapping, never)
    presenter = quiet()
    presenter.restore(out, mapping)
    assert presenter.text_edited() is not None
    assert presenter.result_kind == "none"
    presenter.use_text("plain words\n")
    assert presenter.can_redact
    assert presenter.findings == ()
    with pytest.raises(SafeError, match="restore a redacted file"):
        presenter.save_restored(tmp_path / "back.txt", never)


@pytest.mark.parametrize(
    "text",
    ["a" * (MAX_TEXT_BYTES + 1), "\u00e9" * (MAX_TEXT_BYTES // 2 + 1)],
    ids=["one-byte-characters", "two-byte-characters"],
)
def test_text_over_16_mib_is_refused(text: str) -> None:
    presenter = quiet()
    presenter.load_sample()
    with pytest.raises(SafeError, match="the text is over 16 MiB.*not changed"):
        presenter.use_text(text)
    assert presenter.source_text == demo_text(1)
    pasted = "clipboard text is over 16 MiB.*nothing was pasted"
    with pytest.raises(SafeError, match=pasted):
        presenter.check_paste(text)


def test_text_of_exactly_16_mib_can_be_pasted() -> None:
    quiet().check_paste("a" * MAX_TEXT_BYTES)


def test_a_map_on_the_clipboard_is_not_pasted() -> None:
    presenter = pasted_and_redacted()
    assert presenter._token_map is not None
    text = map_data(presenter._token_map).decode()
    with pytest.raises(SafeError, match="clipboard holds a token map"):
        presenter.check_paste(text)


def test_a_cursor_offset_maps_past_the_labels_before_it() -> None:
    presenter = quiet()
    presenter.load_sample()
    text = presenter.source_text
    shown = "".join(part.text for part in presenter.segments())
    assert all(shown[presenter.shown_offset(i)] == text[i] for i in range(len(text)))
    assert presenter.shown_offset(len(text)) == len(shown)
    first = presenter.findings[0]
    label = len("\u2039AU_TFN\u203a")
    assert presenter.shown_offset(first.end) == first.end + label
