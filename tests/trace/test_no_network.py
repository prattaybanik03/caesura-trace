"""No network module anywhere in the package, and a core that imports no I/O.

Every ``.py`` file under ``src/caesura_trace/`` is parsed with ``ast``, so an
import inside a function or under ``if TYPE_CHECKING:`` counts too.
"""

from __future__ import annotations

import ast
import socket
from pathlib import Path
from typing import NoReturn

import pytest

from caesura_trace import __version__
from caesura_trace.cli import main

PACKAGE_DIR = Path(__file__).resolve().parents[2] / "src" / "caesura_trace"
NETWORK_MODULES = (
    # the standard library
    "socket",
    "ssl",
    "http",
    "urllib",
    "ftplib",
    "smtplib",
    "imaplib",
    "poplib",
    "socketserver",
    "xmlrpc",
    # third-party HTTP clients and model SDKs
    "requests",
    "httpx",
    "aiohttp",
    "urllib3",
    "websockets",
    "openai",
    "anthropic",
)
CORE_MAY_NOT_IMPORT = ("caesura_trace.adapters", "caesura_trace.packs")


def module_name(path: Path) -> list[str]:
    """The dotted name of a file under PACKAGE_DIR, as parts."""
    parts = ["caesura_trace", *path.relative_to(PACKAGE_DIR).with_suffix("").parts]
    return parts[:-1] if parts[-1] == "__init__" else parts


def imported_names(source: str, parts: list[str], is_package: bool) -> list[str]:
    """Every module a source imports, relative imports resolved."""
    found: list[str] = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            found.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                base = parts if is_package else parts[:-1]
                base = base[: len(base) - (node.level - 1)]
                module = ".".join(base + ([node.module] if node.module else []))
            else:
                module = node.module or ""
            found.append(module)
            found.extend(f"{module}.{alias.name}" for alias in node.names)
    return found


def inside(name: str, package: str) -> bool:
    return name == package or name.startswith(package + ".")


def breaches(path: Path, source: str) -> list[str]:
    """The forbidden imports of one file, as 'file imports name' lines."""
    parts = module_name(path)
    names = imported_names(source, parts, path.name == "__init__.py")
    in_core = inside(".".join(parts), "caesura_trace.core")
    found = []
    for name in names:
        if any(inside(name, module) for module in NETWORK_MODULES):
            found.append(f"{path.name} imports {name}")
        if in_core and any(inside(name, layer) for layer in CORE_MAY_NOT_IMPORT):
            found.append(f"{path.name} imports {name}")
    return found


def package_files() -> list[Path]:
    return sorted(PACKAGE_DIR.rglob("*.py"))


def test_package_files_are_found() -> None:
    files = package_files()
    assert PACKAGE_DIR / "cli.py" in files
    assert PACKAGE_DIR / "core" / "__init__.py" in files


def test_no_file_imports_a_network_module_and_core_imports_no_io() -> None:
    found = [
        breach
        for path in package_files()
        for breach in breaches(path, path.read_text(encoding="utf-8"))
    ]
    assert found == []


@pytest.mark.parametrize(
    ("relative", "source"),
    [
        ("cli.py", "import socket\n"),
        ("cli.py", "from urllib.request import urlopen\n"),
        ("cli.py", "def f() -> None:\n    import httpx\n"),
        ("core/scan.py", "from caesura_trace.adapters import clock\n"),
        ("core/scan.py", "from ..packs import au\n"),
        ("core/__init__.py", "from caesura_trace import adapters\n"),
    ],
    ids=["socket", "urllib", "nested", "core-adapters", "core-packs", "core-init"],
)
def test_the_scanner_catches_a_planted_breach(relative: str, source: str) -> None:
    assert breaches(PACKAGE_DIR / relative, source) != []


def test_the_scanner_allows_an_adapter_importing_the_core() -> None:
    source = "from caesura_trace.core.ports import ClockPort\n"
    assert breaches(PACKAGE_DIR / "adapters" / "clock.py", source) == []


def refuse(*args: object, **kwargs: object) -> NoReturn:
    raise AssertionError("a socket was opened")


def test_version_runs_with_sockets_refused(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(socket, "socket", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)
    assert main(["--version"]) == 0
    assert capsys.readouterr().out == f"{__version__}\n"
    assert __version__ == "0.1.0"
