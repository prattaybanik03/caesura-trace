"""The commands, tokens and window buttons the public pages show are real ones."""

from __future__ import annotations

import ast
import html
import re
import shlex
from itertools import product
from pathlib import Path

import pytest

from caesura_trace.benchmark.cli import Parser as BenchParser
from caesura_trace.benchmark.cli import add_options
from caesura_trace.cli import build_parser
from caesura_trace.core.models import TOKEN_PATTERN

ROOT = Path(__file__).resolve().parents[2]
README = (ROOT / "README.md").read_text(encoding="utf-8")
PAGE = (ROOT / "docs/index.html").read_text(encoding="utf-8")
WINDOW = ROOT / "src/caesura_trace/ui/app.py"
PROGRAM = "caesura-trace"


def _commands(lines: list[str]) -> list[str]:
    return [line.strip() for line in lines if line.strip().startswith(PROGRAM + " ")]


def readme_commands() -> list[str]:
    """Lines of ~~~sh blocks and inline code spans that run the program."""
    blocks = re.findall(r"^~~~sh\n(.*?)^~~~$", README, re.MULTILINE | re.DOTALL)
    lines = [line for block in blocks for line in block.splitlines()]
    return _commands(lines + re.findall(r"`([^`\n]+)`", README))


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
