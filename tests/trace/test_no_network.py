"""No network module anywhere in the package, and no way around that rule.

Every ``.py`` file under ``src/caesura_trace/`` is parsed with ``ast``, so an
import inside a function or under ``if TYPE_CHECKING:`` counts too. Modules
that reach the network indirectly (run another program, load a module by
name, call C) and calls that run code from a string are refused as well.
Then the command runs in a fresh process under an audit hook, which sees
every socket event, however it was reached.
"""

from __future__ import annotations

import ast
import subprocess
import sys
from pathlib import Path

import pytest

from caesura_trace import __version__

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
# Modules that reach the network another way: by running a program, loading
# a module by name, calling C, or an event loop or log handler that connects.
INDIRECT_MODULES = (
    "_socket",
    "importlib",
    "subprocess",
    "multiprocessing",
    "ctypes",
    "asyncio",
    "webbrowser",
    "logging.handlers",
)
ALLOWED_INSIDE = ("importlib.metadata",)  # reads the installed package's version
DYNAMIC_CALLS = ("__import__", "exec", "eval", "compile")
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
        if any(inside(name, m) for m in INDIRECT_MODULES) and not any(
            inside(name, m) for m in ALLOWED_INSIDE
        ):
            found.append(f"{path.name} imports {name}")
        if in_core and any(inside(name, layer) for layer in CORE_MAY_NOT_IMPORT):
            found.append(f"{path.name} imports {name}")
    for node in ast.walk(ast.parse(source)):
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id in DYNAMIC_CALLS
        ):
            found.append(f"{path.name} calls {node.func.id}()")
    return found


def package_files() -> list[Path]:
    return sorted(PACKAGE_DIR.rglob("*.py"))


def test_package_files_are_found() -> None:
    files = package_files()
    assert PACKAGE_DIR / "cli.py" in files
    assert PACKAGE_DIR / "core" / "__init__.py" in files


def test_no_file_reaches_the_network_and_core_imports_no_adapter() -> None:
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
        ("cli.py", "import importlib\nimportlib.import_module('socket')\n"),
        ("cli.py", "from importlib import import_module\n"),
        ("cli.py", "__import__('socket')\n"),
        ("cli.py", "exec('import socket')\n"),
        ("cli.py", "eval('1')\n"),
        ("cli.py", "import subprocess\n"),
        ("cli.py", "import logging.handlers\n"),
        ("cli.py", "import asyncio\n"),
        ("cli.py", "import ctypes\n"),
        ("cli.py", "import _socket\n"),
        ("cli.py", "import smtplib\n"),
    ],
    ids=[
        "socket",
        "urllib",
        "nested",
        "core-adapters",
        "core-packs",
        "core-init",
        "importlib",
        "import-module",
        "dunder-import",
        "exec",
        "eval",
        "subprocess",
        "logging-handlers",
        "asyncio",
        "ctypes",
        "underscore-socket",
        "smtplib",
    ],
)
def test_the_scanner_catches_a_planted_breach(relative: str, source: str) -> None:
    assert breaches(PACKAGE_DIR / relative, source) != []


def test_the_scanner_allows_reading_package_metadata() -> None:
    source = "from importlib.metadata import version\n"
    assert breaches(PACKAGE_DIR / "__init__.py", source) == []


def test_the_scanner_allows_an_adapter_importing_the_core() -> None:
    source = "from caesura_trace.core.ports import ClockPort\n"
    assert breaches(PACKAGE_DIR / "adapters" / "clock.py", source) == []


# Runs the command in a fresh process. An audit hook, which cannot be
# removed once added, records every socket event (socket.connect,
# socket.getaddrinfo, ...) however it is reached, and records rather than
# raises, so no "except Exception" in the code can hide it.
AUDITED_RUN = """
import sys
events = []
def hook(event, args):
    if event.startswith("socket."):
        events.append(event)
sys.addaudithook(hook)
from caesura_trace.cli import main
code = main(["--version"])
print("SOCKET-EVENTS", len(events), sorted(set(events)), file=sys.stderr)
sys.exit(code)
"""


def test_version_runs_with_no_socket_event() -> None:
    done = subprocess.run(
        [sys.executable, "-c", AUDITED_RUN],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert done.returncode == 0, done.stderr
    assert done.stdout == f"{__version__}\n"
    assert "SOCKET-EVENTS 0 []" in done.stderr
    assert __version__ == "0.1.0"
