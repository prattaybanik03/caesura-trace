"""No network module anywhere in the package, and none of the common ways round it.

Every ``.py`` file under ``src/caesura_trace/`` is parsed with ``ast``, so an
import inside a function or under ``if TYPE_CHECKING:`` counts too. Modules
that reach the network indirectly (run another program, load a module by
name, call C, a log handler that connects) are refused, and so are calls
that run code from a string, load a module by name or start a program.
Then each command runs in a fresh, isolated process under an audit hook,
which records every socket event and every program start in that process.

The private kit holds the minimum of each list here: narrowing one is the
owner's decision.
"""

from __future__ import annotations

import ast
import json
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
    "logging.config",
    "runpy",
    "pkgutil",
    "zipimport",
    "pty",
    "wsgiref",
    "telnetlib",
    "nntplib",
)
# Reads the installed package's version. Allowed only as "from
# importlib.metadata import ...": "import importlib.metadata" binds importlib.
ALLOWED_INSIDE = ("importlib.metadata",)
# Run code from a string: refused as a bare call or as builtins.NAME(...).
DYNAMIC_CALLS = ("__import__", "exec", "eval", "compile")
# Load a module by name: refused as a method call on anything.
ATTRIBUTE_CALLS = ("import_module",)
# os functions that start another program (prefixes: exec covers execv ...).
OS_CALLS = ("system", "popen", "startfile", "exec", "spawn", "posix_spawn", "fork")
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
            for alias in node.names:
                found.append(alias.name)
                if "." in alias.name and alias.asname is None:
                    found.append(alias.name.split(".")[0])  # the name it binds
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
        is_os_function = inside(name, "os") and name.count(".") == 1
        if is_os_function and name.split(".")[1].startswith(OS_CALLS):
            found.append(f"{path.name} imports {name}")
    tree = ast.parse(source)
    aliases = {  # "import os as o" makes o mean os
        alias.asname: alias.name
        for node in ast.walk(tree)
        if isinstance(node, ast.Import)
        for alias in node.names
        if alias.asname
    }
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        if isinstance(func, ast.Name) and func.id in DYNAMIC_CALLS:
            found.append(f"{path.name} calls {func.id}()")
        if isinstance(func, ast.Attribute):
            owner = func.value.id if isinstance(func.value, ast.Name) else ""
            owner = aliases.get(owner, owner)
            if owner == "builtins" and func.attr in DYNAMIC_CALLS:
                found.append(f"{path.name} calls builtins.{func.attr}()")
            if func.attr in ATTRIBUTE_CALLS:
                found.append(f"{path.name} calls .{func.attr}()")
            if owner == "os" and func.attr.startswith(OS_CALLS):
                found.append(f"{path.name} calls os.{func.attr}()")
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
        ("cli.py", "import importlib.metadata\nimportlib.import_module('x')\n"),
        ("cli.py", "import logging.config\n"),
        ("cli.py", "import runpy\n"),
        ("cli.py", "import os\nos.system('x')\n"),
        ("cli.py", "import os\nos.startfile('x')\n"),
        ("cli.py", "from os import popen\n"),
        ("cli.py", "import builtins\nbuiltins.exec('1')\n"),
        ("cli.py", "loader.import_module('x')\n"),
        ("cli.py", "import os as o\no.system('x')\n"),
        ("cli.py", "import builtins as b\nb.eval('1')\n"),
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
        "importlib-binding",
        "logging-config",
        "runpy",
        "os-system",
        "os-startfile",
        "from-os-popen",
        "builtins-exec",
        "import-module-attribute",
        "aliased-os",
        "aliased-builtins",
    ],
)
def test_the_scanner_catches_a_planted_breach(relative: str, source: str) -> None:
    assert breaches(PACKAGE_DIR / relative, source) != []


def test_the_scanner_allows_an_ordinary_compile_method() -> None:
    source = "import re\nPATTERN = re.compile('x')\n"
    assert breaches(PACKAGE_DIR / "core" / "scan.py", source) == []


def test_the_scanner_allows_reading_package_metadata() -> None:
    source = "from importlib.metadata import version\n"
    assert breaches(PACKAGE_DIR / "__init__.py", source) == []


def test_the_scanner_allows_an_adapter_importing_the_core() -> None:
    source = "from caesura_trace.core.ports import ClockPort\n"
    assert breaches(PACKAGE_DIR / "adapters" / "clock.py", source) == []


# Every command the CLI has. Each later task that adds one adds it here.
COMMANDS: tuple[tuple[str, ...], ...] = (("--version",),)

# Runs a command in a fresh process with -I (isolated: no PYTHONPATH, no
# current folder on the path). An audit hook, which cannot be removed once
# added, records every socket event and every program start in that process
# however it was reached, and records rather than raises, so no "except
# Exception" in the code can hide it. It prints event names only.
AUDITED_RUN = """
import json, sys
WATCHED = ("socket.", "subprocess.Popen", "os.system", "os.exec", "os.posix_spawn",
           "os.spawn", "os.startfile", "os.fork", "webbrowser.open", "ctypes.dlopen")
events = []
def hook(event, args):
    if event.startswith(WATCHED):
        events.append(event)
sys.addaudithook(hook)
from caesura_trace.cli import main
code = main(json.loads(sys.argv[1]))
print("WATCHED-EVENTS", len(events), sorted(set(events)), file=sys.stderr)
sys.exit(code)
"""


@pytest.mark.parametrize("argv", COMMANDS, ids=lambda argv: argv[0].lstrip("-"))
def test_each_command_runs_with_no_socket_or_program_event(
    argv: tuple[str, ...],
) -> None:
    done = subprocess.run(
        [sys.executable, "-I", "-c", AUDITED_RUN, json.dumps(list(argv))],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert done.returncode == 0, done.stderr
    assert "WATCHED-EVENTS 0 []" in done.stderr


def test_version_prints_the_version() -> None:
    done = subprocess.run(
        [sys.executable, "-I", "-m", "caesura_trace", "--version"],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert done.returncode == 0
    assert done.stdout == f"{__version__}\n"
    assert __version__ == "0.1.0"
