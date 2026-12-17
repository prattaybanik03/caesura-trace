"""SYNTHETIC: the window's paste-and-copy round trip, driven without a display.

Every value comes from the seeded sample.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from caesura_trace.adapters.demo import demo_text
from caesura_trace.adapters.files import SafeError, map_data
from caesura_trace.ui import presenter as presenter_module
from caesura_trace.ui.presenter import (
    CLOSE_QUESTION,
    MAX_TEXT_BYTES,
    Presenter,
    attempt,
)

TFN_TOKEN = re.compile(r"\[AU_TFN_1_[A-Z2-7]{6}\]")


def quiet(logs: list[str] | None = None) -> Presenter:
    return Presenter(log=(logs.append if logs is not None else lambda line: None))


def never(question: str) -> bool:
    pytest.fail("asked to replace a file that does not exist")


def values_of(presenter: Presenter) -> list[str]:
    text = presenter.source_text
    return [text[f.start : f.end] for f in presenter.findings]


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
    with pytest.raises(SafeError, match="redact the text before copying"):
        presenter.copy_redacted()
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


def test_copy_redacted_gives_the_tokens_in_place_of_found_values() -> None:
    presenter = pasted_and_redacted()
    copied = presenter.copy_redacted()
    assert copied.text == presenter.result_text
    assert len(TFN_TOKEN.findall(copied.text)) == 1
    assert all(value not in copied.text for value in values_of(presenter))
    # Trace can miss a value, so the message claims only what it replaced.
    assert "no values" not in copied.message
    assert "found values are tokens" in copied.message
    assert "check it before sharing" in copied.message
    assert "nothing was saved" in copied.message


def test_a_reply_is_restored_with_the_map_held_in_memory() -> None:
    presenter = pasted_and_redacted()
    token = TFN_TOKEN.findall(presenter.copy_redacted().text)[0]
    tfn = values_of(presenter)[0]
    reply = f"About {token} and {token.lower().replace('_', chr(92) + '_')}.\n"

    message = presenter.restore_reply(reply)

    assert presenter.restored_reply == f"About {tfn} and {tfn}.\n"
    assert message == (
        "restored 2 tokens (1 written differently by the reply); nothing was saved"
    )
    copied = presenter.copy_restored()
    assert copied.text == presenter.restored_reply
    assert "nothing was saved" in copied.message
    assert tfn not in message + copied.message


def test_copy_restored_warns_that_clipboard_history_can_keep_the_values() -> None:
    presenter = pasted_and_redacted()
    presenter.restore_reply(presenter.copy_redacted().text)
    message = presenter.copy_restored().message
    assert "clipboard history or sync can keep them" in message
    assert message.endswith("nothing was saved.")
    assert len(message) <= 120


def test_the_map_in_memory_outlives_an_edit_of_the_text() -> None:
    presenter = pasted_and_redacted()
    token = TFN_TOKEN.findall(presenter.copy_redacted().text)[0]
    presenter.text_edited()
    presenter.use_text("something else\n")
    presenter.restore_reply(f"{token}\n")
    assert presenter.restored_reply == f"{values_of(pasted_and_redacted())[0]}\n"


def test_a_reply_is_restored_with_a_map_file_when_none_is_in_memory(
    tmp_path: Path,
) -> None:
    first = pasted_and_redacted()
    out, mapping = tmp_path / "redacted.txt", tmp_path / "map.json"
    first.save_redacted(out, mapping, never)
    reply = f"Reply:\n{first.result_text}"

    second = quiet()
    assert not second.has_session_map
    with pytest.raises(SafeError, match="choose the map saved with the redaction"):
        second.restore_reply(reply)
    message = second.restore_reply(reply, mapping)
    assert second.restored_reply == f"Reply:\n{demo_text(1)}"
    assert message == "restored 6 tokens; nothing was saved"


def test_a_reply_to_another_redaction_is_refused() -> None:
    other = pasted_and_redacted().copy_redacted().text
    presenter = pasted_and_redacted()
    with pytest.raises(SafeError, match="answers a different redaction"):
        presenter.restore_reply(other)
    assert presenter.restored_reply is None


def test_restore_and_copy_need_a_reply_first() -> None:
    presenter = pasted_and_redacted()
    with pytest.raises(SafeError, match="paste the reply"):
        presenter.restore_reply(" \n")
    with pytest.raises(SafeError, match="restore a reply before copying"):
        presenter.copy_restored()
    presenter.restore_reply("no tokens here\n")
    presenter.reply_edited()
    assert presenter.restored_reply is None


def test_closing_asks_only_while_a_map_exists_only_in_memory(tmp_path: Path) -> None:
    presenter = quiet()
    assert presenter.close_question() is None
    presenter.load_sample()
    assert presenter.close_question() is None
    presenter.redact()
    question = presenter.close_question()
    assert question == CLOSE_QUESTION
    assert "cannot be restored" in question
    presenter.text_edited()
    assert presenter.close_question() == CLOSE_QUESTION
    presenter.load_sample()
    presenter.redact()
    presenter.save_redacted(tmp_path / "out.txt", tmp_path / "map.json", never)
    assert presenter.close_question() is None
    presenter.redact()
    assert presenter.close_question() == CLOSE_QUESTION

    plain = quiet()
    plain.use_text("no identifiers here\n")
    plain.redact()
    assert plain.close_question() is None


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
    presenter.redact()
    with pytest.raises(SafeError, match="reply is over 16 MiB"):
        presenter.restore_reply(text)
    assert presenter.restored_reply is None


def test_text_of_exactly_16_mib_can_be_pasted() -> None:
    quiet().check_paste("a" * MAX_TEXT_BYTES)


def test_a_map_on_the_clipboard_is_not_pasted() -> None:
    presenter = pasted_and_redacted()
    assert presenter._session_map is not None
    text = map_data(presenter._session_map).decode()
    with pytest.raises(SafeError, match="clipboard holds a token map"):
        presenter.check_paste(text)


def test_the_paste_flow_writes_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def refuse(*args: object, **kwargs: object) -> None:
        pytest.fail("the paste flow wrote a file")

    for name in ("publish", "publish_pair", "append_receipt"):
        monkeypatch.setattr(presenter_module, name, refuse)
    monkeypatch.chdir(tmp_path)
    presenter = pasted_and_redacted()
    copied = presenter.copy_redacted()
    message = presenter.restore_reply(copied.text)
    restored = presenter.copy_restored()
    assert restored.text == demo_text(1)
    assert "nothing was saved" in message
    assert list(tmp_path.iterdir()) == []


def test_round_trip_messages_and_logs_hold_no_values() -> None:
    logs: list[str] = []
    presenter = pasted_and_redacted(logs)
    values = values_of(presenter)
    copied = presenter.copy_redacted()
    messages = [
        presenter.summary(),
        copied.message,
        presenter.restore_reply(copied.text),
        presenter.copy_restored().message,
        str(presenter.text_edited()),
    ]
    _, refused = attempt(lambda: presenter.use_text("a" * (MAX_TEXT_BYTES + 1)))
    messages.append(str(refused))
    records = [json.loads(line) for line in logs]
    assert [r["action"] for r in records] == [
        "edit",
        "redact",
        "copy redacted",
        "restore reply",
        "copy restored",
        "edit",
    ]
    assert records[-1]["error"] == "SafeError"
    for text in [*messages, *logs]:
        assert all(value not in text for value in values)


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
