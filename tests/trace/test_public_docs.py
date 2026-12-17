"""The commands, outputs, tokens and window buttons the public pages show are real.

SYNTHETIC: the only identifier values are the seeded demo sample's.
"""

from __future__ import annotations

import ast
import html
import json
import re
import shlex
import subprocess
from itertools import product
from pathlib import Path
from typing import get_args

import pytest

from caesura_trace.adapters.demo import demo_text
from caesura_trace.adapters.folders import MAX_FOLDER_FILES, SkipReason
from caesura_trace.benchmark.cli import Parser as BenchParser
from caesura_trace.benchmark.cli import add_options
from caesura_trace.cli import build_parser, main
from caesura_trace.core.models import TOKEN_BODY, TOKEN_PATTERN, TokenMap
from caesura_trace.core.packs import kind_order
from caesura_trace.core.redact import rehydrate
from caesura_trace.packs import DEFAULT_PACKS

ROOT = Path(__file__).resolve().parents[2]
README = (ROOT / "README.md").read_text(encoding="utf-8")
PAGE = (ROOT / "docs/index.html").read_text(encoding="utf-8")
WINDOW = ROOT / "src/caesura_trace/ui/app.py"
PROGRAM = "caesura-trace"


def _commands(lines: list[str]) -> list[str]:
    return [line.strip() for line in lines if line.strip().startswith(PROGRAM + " ")]


def readme_commands(text: str = README) -> list[str]:
    """Lines of ~~~sh blocks and inline code spans that run the program."""
    blocks = re.findall(r"^~~~sh\n(.*?)^~~~$", text, re.MULTILINE | re.DOTALL)
    lines = [line for block in blocks for line in block.splitlines()]
    return _commands(lines + re.findall(r"`([^`\n]+)`", text))


def page_commands() -> list[str]:
    """Lines of the page's code elements that run the program."""
    blocks = re.findall(r"<code>(.*?)</code>", PAGE, re.DOTALL)
    return _commands([line for b in blocks for line in html.unescape(b).splitlines()])


COMMANDS = readme_commands() + page_commands()


def test_the_docs_show_commands() -> None:
    assert len(readme_commands()) >= 5
    assert len(page_commands()) >= 3


def _parse(arguments: list[str]) -> object:
    """0 when the arguments parse; a refusal raises. --help and --version exit."""
    try:
        if arguments[:1] == ["bench"]:
            bench = BenchParser(prog=f"{PROGRAM} bench")
            add_options(bench)
            bench.parse_args(arguments[1:])
        else:
            build_parser().parse_args(arguments)
    except SystemExit as stop:
        return stop.code
    return 0


@pytest.mark.parametrize(
    "command", COMMANDS, ids=[f"command-{i}" for i in range(len(COMMANDS))]
)
def test_each_command_the_docs_show_parses(
    command: str, capsys: pytest.CaptureFixture[str]
) -> None:
    arguments = shlex.split(command)[1:]
    if len(arguments) == 1:
        # A bare "caesura-trace scan" in prose names a command: it must exist.
        arguments.append("--help")
    assert _parse(arguments) == 0
    capsys.readouterr()


def test_tokens_the_docs_show_have_the_real_shape() -> None:
    """A tag holds only the six base32 characters the program draws."""
    shaped = re.compile(r"\[[A-Z][A-Z0-9_]*_[0-9]+_[A-Z0-9]{6}\]")
    tokens = shaped.findall(README) + shaped.findall(PAGE)
    assert tokens
    wrong = [token for token in tokens if not re.fullmatch(TOKEN_PATTERN, token)]
    assert wrong == []


def _strings(node: ast.expr) -> list[str]:
    """Every text an expression can give, for constants and simple f-strings."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return [node.value]
    if isinstance(node, ast.IfExp):
        return _strings(node.body) + _strings(node.orelse)
    if isinstance(node, ast.FormattedValue):
        return _strings(node.value)
    if isinstance(node, ast.JoinedStr):
        parts = [_strings(value) for value in node.values]
        return ["".join(chosen) for chosen in product(*parts)]
    return []


def window_texts() -> set[str]:
    tree = ast.parse(WINDOW.read_text(encoding="utf-8"))
    return {
        text
        for node in ast.walk(tree)
        if isinstance(node, ast.expr)
        for text in _strings(node)
    }


def test_button_names_the_readme_shows_are_the_windows() -> None:
    """Each bold name is a button label, with or without its shortcut."""
    names = set(re.findall(r"\*\*([^*\n]+)\*\*", README))
    assert {"Redact", "Copy redacted", "Restore reply", "Copy restored"} <= names
    texts = window_texts()
    missing = [
        name
        for name in sorted(names)
        if not any(text == name or text.startswith(name + " (") for text in texts)
    ]
    assert missing == []


ROUND_TRIP = (
    "Ask an AI about a document with the identifiers Trace finds replaced by tokens"
)
FOLDERS = "Scan a folder"


def sections() -> dict[str, str]:
    """The README's level-two sections by title, in order."""
    parts = re.split(r"^## (.+)$", README, flags=re.MULTILINE)
    return dict(zip(parts[1::2], parts[2::2], strict=True))


def section(title: str) -> str:
    return sections()[title]


def flat(text: str) -> str:
    return " ".join(text.split())


def run(command: str) -> int:
    return main(shlex.split(command)[1:])


def test_the_first_usage_section_is_the_ai_round_trip() -> None:
    titles = list(sections())
    assert titles[titles.index("Install") + 1] == ROUND_TRIP
    body = section(ROUND_TRIP)
    window = [
        "**Paste**",
        "**Open file…**",
        "**Redact**",
        "**Copy redacted**",
        "**Restore reply**",
        "**Copy restored**",
        "**Save redacted…**",
    ]
    places = [body.index(step) for step in window]
    assert places == sorted(places)
    commands = readme_commands(body)
    redact = next(c for c in commands if c.startswith(f"{PROGRAM} redact "))
    restore = next(c for c in commands if c.startswith(f"{PROGRAM} rehydrate "))
    assert commands.index(redact) < commands.index(restore)
    for command in (redact, restore):
        assert {"--out", "--map"} <= set(shlex.split(command))
    plain = flat(body)
    assert "exactly as written" in plain
    for words in (
        "names only where the text labels them",
        "names in free text",
        "street addresses",
        "not automatically safe",
    ):
        assert words in plain


def test_no_text_says_trace_skips_every_name() -> None:
    """Labelled names are found, so no text says names are left alone."""
    for text in (flat(README), flat(PAGE)):
        assert "not names, street addresses" not in text
        assert "names only where the text labels them" in text


def test_the_round_trip_claims_only_the_values_trace_replaced() -> None:
    """Trace can miss a value, so no text says the AI gets none of them."""
    for text in (flat(README), flat(PAGE)):
        for claim in ("without giving it", "no values,", "tokens and no values"):
            assert claim not in text
    body = flat(section(ROUND_TRIP))
    assert "anything Trace did not find stays as written" in body
    assert "Clipboard history and clipboard sync tools can keep a copy" in body
    window = flat(section("Desktop window"))
    assert "tokens in place of the values Trace found" in window
    assert "anything Trace did not find stays as written" in window
    page = flat(PAGE)
    assert "anything it did not find stays as written" in page
    assert "clipboard history or sync tools can keep a copy" in page


def github_anchor(heading: str) -> str:
    """The anchor GitHub gives a heading: lower case, punctuation dropped."""
    kept = re.sub(r"[^\w\- ]", "", heading.strip().lower())
    return kept.replace(" ", "-")


def test_every_link_within_the_readme_and_page_names_a_heading() -> None:
    headings = re.findall(r"^#{1,6} (.+)$", README, re.MULTILINE)
    anchors = {github_anchor(heading) for heading in headings}
    links = re.findall(r"\]\(#([^)\s]+)\)", README)
    assert github_anchor(ROUND_TRIP) in links
    assert [link for link in links if link not in anchors] == []
    ids = set(re.findall(r'\sid="([^"]+)"', PAGE))
    hrefs = re.findall(r'href="#([^"]+)"', PAGE)
    assert hrefs
    assert [href for href in hrefs if href not in ids] == []


def test_the_page_shows_the_same_round_trip() -> None:
    commands = readme_commands(section(ROUND_TRIP))
    shown = page_commands()
    for verb in ("redact", "rehydrate"):
        command = next(c for c in commands if c.startswith(f"{PROGRAM} {verb} "))
        assert command in shown
    assert "exactly as written" in flat(PAGE)


def test_the_round_trip_commands_the_readme_shows_run_as_it_says(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Run the section's own commands on the seeded sample and a written reply."""
    monkeypatch.chdir(tmp_path)
    body = section(ROUND_TRIP)
    commands = readme_commands(body)
    demo = next(c for c in commands if c.startswith(f"{PROGRAM} demo "))
    redact = next(c for c in commands if c.startswith(f"{PROGRAM} redact "))
    restore = next(c for c in commands if c.startswith(f"{PROGRAM} rehydrate "))
    assert run(demo) == 0
    assert run(redact) == 0
    out = shlex.split(redact)[shlex.split(redact).index("--out") + 1]
    exact, lower, escaped, broken = re.findall(
        TOKEN_BODY, Path(out).read_text(encoding="utf-8")
    )[:4]
    escaped = "\\[" + escaped[1:-1].replace("_", "\\_") + "\\]"
    reply = f"{exact} {lower.lower()} {escaped} {broken[1:]}\n"
    Path(shlex.split(restore)[2]).write_text(reply, encoding="utf-8")
    capsys.readouterr()
    assert run(restore) == 0
    errors = capsys.readouterr().err.splitlines()
    summary = next(line for line in errors if line.startswith("restored "))
    assert summary == (
        "restored 3 tokens (2 written differently by the reply); "
        "1 token-like text was not restored; check it by hand"
    )
    assert f"\n{summary}\n" in body


DOCUMENTED = {  # a form the README shows -> restored, rewritten, not restored, unknown
    "[au_tfn_1_k7qw2m]": (1, 1, 0, 0),
    "\\[AU\\_TFN\\_1\\_K7QW2M\\]": (1, 1, 0, 0),
    "AU_TFN_1_K7QW2M]": (0, 0, 1, 0),
    "[AU TFN 1 K7QW2M]": (0, 0, 1, 0),
    "[AU_TFN_2_K7QW2M]": (0, 0, 0, 1),
}


@pytest.mark.parametrize(
    ("form", "expected"),
    DOCUMENTED.items(),
    ids=["lower", "escaped", "no_bracket", "spaces", "not_in_map"],
)
def test_each_changed_token_the_readme_shows_does_what_it_says(
    form: str, expected: tuple[int, int, int, int]
) -> None:
    assert f"`{form}`" in section(ROUND_TRIP)
    token_map = TokenMap(tag="K7QW2M", tokens={"[AU_TFN_1_K7QW2M]": "synthetic-1"})
    result = rehydrate(f"See {form}.", token_map, kind_order(DEFAULT_PACKS))
    counts = (result.restored, result.rewritten, result.not_restored)
    assert (*counts, len(result.unknown_tokens)) == expected


def test_the_folder_scan_output_the_readme_shows_is_real(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    body = section(FOLDERS)
    command = next(c for c in readme_commands(body) if c.startswith(f"{PROGRAM} scan "))
    folder = tmp_path / shlex.split(command)[2]
    (folder / ".git").mkdir(parents=True)
    (folder / ".git" / "HEAD").write_text("synthetic\n", encoding="utf-8")
    (folder / "letter.txt").write_text(demo_text(1), encoding="utf-8")
    (folder / "notes.txt").write_text("nothing to find\n", encoding="utf-8")
    (folder / "photo.png").write_bytes(b"\x89PNG\r\n\x1a\n\x00")
    monkeypatch.chdir(tmp_path)
    capsys.readouterr()
    assert run(command) == 0
    out, err = capsys.readouterr()
    assert out
    for line in out.splitlines():
        assert f"\n{line}\n" in body
    summary = next(line for line in err.splitlines() if " scanned, " in line)
    assert f"\n{summary}\n" in body
    assert run(f"{command} --format json") == 0
    keys = json.loads(capsys.readouterr().out)
    for name in [*keys, *get_args(SkipReason)]:
        assert f"`{name}`" in body
    limit = f"folder holds more than {MAX_FOLDER_FILES:,} files; scan a smaller folder"
    assert limit in flat(body)


PUBLIC_PAGES = {
    "readme": "README.md",
    "page": "docs/index.html",
    "bench": "bench/README.md",
}

# Wording that was once public and false, matched without regard to case.
FALSE_PHRASES = {
    # Labelled names are found, so no page says names are left alone.
    "names-left-alone": r"\bnot names, street addresses|\bknows, not names\b",
    "names-not-looked-for": r"\bdoes not look for names\b(?! in free text)",
    # Trace can miss a value, so no page says the copied text holds none.
    "tokens-and-no-values": r"\btokens,? (?:and )?no values\b",
    "ai-never-sees-identifiers": r"\bwithout giving it the (?:identifiers|tfn)\b",
    # The comparison with another detector was dropped from the benchmark.
    "dropped-comparison": r"presidio",
}

PLANTED = {
    "names-left-alone": "Trace removes the kinds it knows, not names, street "
    "addresses or other details.",
    "names-not-looked-for": "It does not look for names, street addresses or "
    "anything else.",
    "tokens-and-no-values": "The copied text holds tokens and no values.",
    "ai-never-sees-identifiers": "Ask an AI about a document without giving it "
    "the identifiers.",
    "dropped-comparison": "The benchmark compares Trace with Presidio.",
}


def false_phrases(text: str) -> list[str]:
    """The names of the false phrases the text holds."""
    plain = flat(text)
    return [
        name
        for name, pattern in FALSE_PHRASES.items()
        if re.search(pattern, plain, re.IGNORECASE)
    ]


@pytest.mark.parametrize("name", PLANTED, ids=list(PLANTED))
def test_a_planted_false_phrase_is_caught(name: str) -> None:
    assert false_phrases(f"{README}\n{PLANTED[name]}\n") == [name]


@pytest.mark.parametrize("page", PUBLIC_PAGES.values(), ids=list(PUBLIC_PAGES))
def test_no_public_page_holds_a_false_phrase(page: str) -> None:
    assert false_phrases((ROOT / page).read_text(encoding="utf-8")) == []


def tracked_files() -> list[Path]:
    """The files git tracks, or every file under the root outside a clone."""
    try:
        listed = subprocess.run(
            ["git", "ls-files", "-z"], cwd=ROOT, capture_output=True, check=True
        ).stdout
    except (OSError, subprocess.CalledProcessError):
        listed = b""
    if listed:
        return [ROOT / name for name in listed.decode("utf-8").split("\0") if name]
    return [
        path
        for path in ROOT.rglob("*")
        if path.is_file()
        and not any(
            part.startswith(".") or part == "__pycache__"
            for part in path.relative_to(ROOT).parts
        )
    ]


LATER_VERSION = re.compile(r"\bv0\.2\b", re.IGNORECASE)


def test_no_tracked_file_promises_a_later_version() -> None:
    """0.1.0 is the whole open release: no file points to a version after it."""
    files = tracked_files()
    assert files
    promising = [
        path.relative_to(ROOT).as_posix()
        for path in files
        if path.is_file()
        and LATER_VERSION.search(path.read_bytes().decode("utf-8", "replace"))
    ]
    assert promising == []
