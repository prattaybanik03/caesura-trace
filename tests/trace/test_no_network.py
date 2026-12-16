"""No network module anywhere in the package, and none of the common ways round it.

Every ``.py`` file under ``src/caesura_trace/`` is parsed with ``ast``, so an
import inside a function or under ``if TYPE_CHECKING:`` counts too. Modules
that reach the network indirectly (run another program, load a module by
name, call C, a log handler that connects) are refused, and so are calls
that run code from a string, load a module by name or start a program.
Then each command runs in a fresh, isolated process under an audit hook,
which records every socket event and every program start in that process.
"""

from __future__ import annotations

import ast
import json
import os
import re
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


GIT_ADAPTER = PACKAGE_DIR / "benchmark" / "_git_provenance.py"
GIT_CALL = ast.parse(
    """subprocess.run(
        [
            str(git), "--no-pager", "-c", "core.fsmonitor=false",
            "-c", f"core.attributesfile={os.devnull}",
            "-c", f"core.excludesfile={os.devnull}", *_COMMANDS[probe],
        ],
        executable=git, cwd=cwd, env=env, capture_output=True, check=True,
        timeout=15, encoding="utf-8",
    )""",
    mode="eval",
).body


def _has_only_scoped_git(tree: ast.Module) -> bool:
    nodes = list(ast.walk(tree))
    commands = [
        node.value
        for node in nodes
        if isinstance(node, ast.AnnAssign)
        and isinstance(node.target, ast.Name)
        and node.target.id == "_COMMANDS"
    ]
    expected = {
        "config": ("config", "--no-includes", "--show-scope", "--name-only", "--list"),
        "root": ("rev-parse", "--show-toplevel"),
        "commit": ("rev-parse", "HEAD"),
        "index": ("ls-files", "-v", "--stage", "-z"),
        "status": (
            "status",
            "--porcelain",
            "--untracked-files=all",
            "--ignore-submodules=all",
            "--",
            ".",
            ":(exclude)bench/results/**",
        ),
    }
    if len(commands) != 1 or commands[0] is None:
        return False
    try:
        if ast.literal_eval(commands[0]) != expected:
            return False
    except (ValueError, TypeError):
        return False
    bindings = [
        node for node in nodes if isinstance(node, ast.Name) and node.id == "subprocess"
    ]
    uses = [
        node
        for node in nodes
        if isinstance(node, ast.Attribute) and node.value in bindings
    ]
    calls = [
        node
        for node in nodes
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func in uses
        and node.func.attr == "run"
    ]
    return (
        len(bindings) == len(uses) == 2
        and sorted(node.attr for node in uses) == ["SubprocessError", "run"]
        and len(calls) == 1
        and ast.dump(calls[0]) == ast.dump(GIT_CALL)
    )


def breaches(path: Path, source: str) -> list[str]:
    """The forbidden imports of one file, as 'file imports name' lines."""
    parts = module_name(path)
    tree = ast.parse(source)
    names = imported_names(source, parts, path.name == "__init__.py")
    in_core = inside(".".join(parts), "caesura_trace.core")
    found = []
    for name in names:
        if name == "subprocess" and path == GIT_ADAPTER and _has_only_scoped_git(tree):
            continue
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


def test_git_adapter_rejects_a_different_process() -> None:
    source = GIT_ADAPTER.read_text(encoding="utf-8")
    assert breaches(GIT_ADAPTER, source.replace("str(git),", '"curl",'))


def test_git_adapter_rejects_shell_execution() -> None:
    source = GIT_ADAPTER.read_text(encoding="utf-8")
    assert breaches(GIT_ADAPTER, source.replace("capture_output=True,", "shell=True,"))


def test_git_adapter_rejects_an_added_git_command() -> None:
    source = GIT_ADAPTER.read_text(encoding="utf-8")
    assert breaches(GIT_ADAPTER, source.replace('("rev-parse", "HEAD")', '("fetch",)'))


@pytest.mark.parametrize(
    "key",
    [
        "filter.custom.process",
        "include.path",
        "includeif.x.path",
        "core.attributesfile",
        "core.excludesfile",
        "core.worktree",
        "extensions.partialclone",
        "remote.origin.promisor",
    ],
)
def test_provenance_refuses_configured_helpers(
    key: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    from caesura_trace.benchmark import _git_provenance

    def config_only(probe: _git_provenance.Probe, cwd: Path) -> str:
        assert probe == "config"
        return f"local\t{key}"

    monkeypatch.chdir(PACKAGE_DIR.parents[1])
    monkeypatch.setattr(_git_provenance, "_git", config_only)
    with pytest.raises(_git_provenance.ProvenanceError, match="external settings"):
        _git_provenance.read_provenance()


@pytest.mark.parametrize("flag", ["--assume-unchanged", "--skip-worktree"])
def test_provenance_rejects_concealed_changes_in_real_index(
    flag: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from caesura_trace.benchmark import _git_provenance

    monkeypatch.chdir(tmp_path)
    module = tmp_path / "src/caesura_trace/benchmark/_git_provenance.py"
    monkeypatch.setattr(_git_provenance, "__file__", str(module))
    foreign_index = tmp_path / "inherited-index"
    monkeypatch.setenv("GIT_INDEX_FILE", str(foreign_index))
    env = {
        key: value
        for key, value in os.environ.items()
        if not key.upper().startswith("GIT_")
    }
    env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")

    def fixture_git(*args: str) -> None:
        subprocess.run(["git", *args], cwd=tmp_path, env=env, check=True, timeout=15)

    fixture_git("init", "--quiet")
    tracked = tmp_path / "marker.txt"
    tracked.write_text("original", encoding="utf-8")
    fixture_git("add", "marker.txt")
    fixture_git("update-index", flag, "marker.txt")
    assert not foreign_index.exists()
    tracked.write_text("changed", encoding="utf-8")
    with pytest.raises(_git_provenance.ProvenanceError, match="fully checked-out"):
        _git_provenance.read_provenance()


def test_git_executable_cannot_come_from_checkout(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from caesura_trace.benchmark import _git_provenance

    name = "git.exe" if sys.platform == "win32" else "git"
    monkeypatch.setattr(
        "caesura_trace.benchmark._git_provenance.shutil.which",
        lambda *args, **kwargs: str(tmp_path / name),
    )
    with pytest.raises(_git_provenance.ProvenanceError, match="local executable path"):
        _git_provenance._git_executable(tmp_path)


def test_git_object_indirection_is_refused(tmp_path: Path) -> None:
    from caesura_trace.benchmark import _git_provenance

    directory = tmp_path / ".git" / "objects" / "info"
    directory.mkdir(parents=True)
    (directory / "alternates").write_text("other-store\n", encoding="utf-8")
    with pytest.raises(_git_provenance.ProvenanceError, match="self-contained"):
        _git_provenance._check_repository(tmp_path)


# The window may not name a network module, a browser or Tcl's own socket
# command, even in a string, and may not reach the Tcl interpreter: a Tcl
# socket opened there would not pass through Python's audit hooks.
UI_DIR = PACKAGE_DIR / "ui"
UI_REFUSED_WORDS = re.compile(
    r"(?i)(?<![a-z])(?:socket|https?|urllib|ssl|webbrowser)(?![a-z])"
)
# tk is the interpreter behind every widget; the others run Tcl commands
# (call, eval, evalfile, the expr family, send to another application) or
# make a new interpreter (Tcl).
UI_REFUSED_ATTRIBUTES = (
    "tk",
    "call",
    "eval",
    "evalfile",
    "exprstring",
    "exprboolean",
    "exprlong",
    "exprdouble",
    "createcommand",
    "send",
    "Tcl",
)
# A new interpreter, by name: "from tkinter import Tcl" then Tcl().
UI_REFUSED_NAMES = ("Tcl",)
# The one permitted direct Tcl call. On X11, Tk's send command lets any
# client of the same X display run Tcl in this window; Tk's send manual says
# an application whose send command is removed answers no send request and
# makes none. app.py removes it right after making the root window. Only this
# exact statement, once, and only in app.py, is allowed: no other guard,
# command, argument, receiver or branch.
SEND_REMOVAL_SOURCE = (
    'if root._windowingsystem == "x11":\n    root.tk.call("rename", "send", "")\n'
)
SEND_REMOVAL = ast.dump(ast.parse(SEND_REMOVAL_SOURCE).body[0])


# A string where Tk expects a callback is run as a Tcl script, so the window
# passes Python callables only. The script's position in each binding call
# (bind, bind_all, protocol and wm_protocol take it second, bind_class and
# tag_bind third), and any keyword, item key or key of a dict of options
# ending in "command" (command, xscrollcommand, yscrollcommand,
# validatecommand, invalidcommand, postcommand).
UI_SCRIPT_POSITIONS = {
    "bind": 1,
    "bind_all": 1,
    "protocol": 1,
    "wm_protocol": 1,
    "bind_class": 2,
    "tag_bind": 2,
}


def _option_scripts(node: ast.Call) -> list[str]:
    """Keys ending in "command" whose value is text, in dicts passed to node."""
    found = []
    values = [*node.args, *(keyword.value for keyword in node.keywords)]
    for value in values:
        if isinstance(value, ast.Dict):
            for key, item in zip(value.keys, value.values, strict=True):
                if (
                    isinstance(key, ast.Constant)
                    and isinstance(key.value, str)
                    and key.value.endswith("command")
                    and _is_text(item)
                ):
                    found.append(key.value)
    return found


def _is_text(node: ast.expr) -> bool:
    return isinstance(node, ast.JoinedStr) or (
        isinstance(node, ast.Constant) and isinstance(node.value, str)
    )


def _script_strings(path: Path, tree: ast.Module) -> list[str]:
    """Strings handed to Tk as a callback, which Tk would run as Tcl."""
    found = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            name = node.func.attr
            position = UI_SCRIPT_POSITIONS.get(name)
            script = None
            if position is not None and len(node.args) > position:
                script = node.args[position]
            if script is not None and _is_text(script):
                found.append(f"{path.name} passes a Tcl script to {name}")
            for keyword in node.keywords:
                is_script = keyword.arg is not None and (
                    keyword.arg.endswith("command")
                    or (position is not None and keyword.arg == "func")
                )
                if is_script and _is_text(keyword.value):
                    found.append(f"{path.name} passes a Tcl script as {keyword.arg}")
        if isinstance(node, ast.Call):
            found.extend(
                f"{path.name} passes a Tcl script as {key}"
                for key in _option_scripts(node)
            )
        if isinstance(node, ast.Assign) and _is_text(node.value):
            for target in node.targets:
                key = target.slice if isinstance(target, ast.Subscript) else None
                item = key.value if isinstance(key, ast.Constant) else None
                if isinstance(item, str) and item.endswith("command"):
                    found.append(f"{path.name} passes a Tcl script as {item}")
    return found


def _send_removal(path: Path, tree: ast.Module) -> set[int]:
    """The ids of the .tk and .call nodes of the one permitted Tcl call."""
    found = [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.If) and ast.dump(node) == SEND_REMOVAL
    ]
    if path != UI_DIR / "app.py" or len(found) != 1:
        return set()
    statement = found[0].body[0]
    assert isinstance(statement, ast.Expr)
    assert isinstance(statement.value, ast.Call)
    call = statement.value.func
    assert isinstance(call, ast.Attribute)
    return {id(call), id(call.value)}


def ui_breaches(path: Path, source: str) -> list[str]:
    """Network words and direct Tcl access in one window file."""
    found = list(breaches(path, source))
    tree = ast.parse(source)
    permitted = _send_removal(path, tree)
    found.extend(_script_strings(path, tree))
    for node in ast.walk(tree):
        words: list[str] = []
        if isinstance(node, ast.Name):
            words.append(node.id)
        elif isinstance(node, ast.Attribute):
            words.append(node.attr)
            if node.attr in UI_REFUSED_ATTRIBUTES and id(node) not in permitted:
                found.append(f"{path.name} uses .{node.attr}")
        elif isinstance(node, ast.alias):
            words.extend(filter(None, (node.name, node.asname)))
            if node.name.split(".")[-1] in UI_REFUSED_NAMES:
                found.append(f"{path.name} imports {node.name}")
        elif isinstance(node, ast.ImportFrom) and node.module:
            words.append(node.module)
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            words.append(node.value)
        if isinstance(node, ast.Name) and node.id in UI_REFUSED_NAMES:
            found.append(f"{path.name} uses {node.id}")
        found.extend(
            f"{path.name} names {match[0].lower()}"
            for word in words
            for match in UI_REFUSED_WORDS.finditer(word)
        )
    return found


def test_the_window_names_no_network_and_reaches_no_tcl() -> None:
    files = sorted(UI_DIR.rglob("*.py"))
    assert {path.name for path in files} >= {"__init__.py", "app.py", "presenter.py"}
    assert [b for p in files for b in ui_breaches(p, p.read_text("utf-8"))] == []


@pytest.mark.parametrize(
    "source",
    [
        "root.tk.call('after', 1)\n",
        "root.call('after', 1)\n",
        "root.eval('after 1')\n",
        "root.send('other', 'exit')\n",
        "from tkinter import Tcl\n",
        "interpreter = tkinter.Tcl()\n",
        "COMMAND = 'Socket'\n",
        "HOME = 'https://example.org'\n",
        "from http import client\n",
        "import webbrowser\n",
        "use_ssl = True\n",
    ],
    ids=[
        "tk-call",
        "root-call",
        "root-eval",
        "send",
        "import-tcl",
        "new-tcl",
        "tcl-socket-string",
        "url",
        "http",
        "webbrowser",
        "ssl-name",
    ],
)
def test_the_window_rule_catches_a_planted_breach(source: str) -> None:
    assert ui_breaches(UI_DIR / "app.py", source) != []


def test_the_window_rule_allows_ordinary_widget_calls() -> None:
    source = "root.title('Caesura Trace')\ntext.insert('end', 'classless')\n"
    assert ui_breaches(UI_DIR / "app.py", source) == []


# Drives the presenter through scan, redact, save and restore in a fresh
# process. The audit hook raises on every watched event, and records it, so
# an "except Exception" that swallows the refusal still shows in the count.
PRESENTER_RUN = """
import sys
from pathlib import Path
WATCHED = ("socket.", "subprocess.Popen", "os.system", "os.exec", "os.posix_spawn",
           "os.spawn", "os.startfile", "os.fork", "webbrowser.open", "ctypes.dlopen")
events = []
def hook(event, args):
    if event.startswith(WATCHED):
        events.append(event)
        raise RuntimeError("refused")
sys.addaudithook(hook)
from caesura_trace.ui.presenter import Presenter
folder = Path(sys.argv[1])
out, mapping = folder / "redacted.txt", folder / "map.json"
first = Presenter(log=lambda line: None)
first.load_sample()
first.redact()
assert first.save_redacted(out, mapping, lambda question: False).written
second = Presenter(log=lambda line: None)
second.restore(out, mapping)
assert second.save_restored(folder / "restored.txt", lambda question: False).written
assert second.result_text == first.source_text
print("WATCHED-EVENTS", len(events), sorted(set(events)), file=sys.stderr)
"""


def test_the_presenter_runs_with_no_socket_or_program_event(tmp_path: Path) -> None:
    done = subprocess.run(
        [sys.executable, "-I", "-c", PRESENTER_RUN, str(tmp_path)],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert done.returncode == 0, done.stderr
    assert "WATCHED-EVENTS 0 []" in done.stderr
    assert (tmp_path / "restored.txt").exists()


# Every command except ui, run in one fresh process: none may load the
# window or its toolkit.
OTHER_COMMANDS_RUN = """
import json, os, sys
from caesura_trace.cli import main
os.chdir(sys.argv[1])
codes = [
    main(["--version"]),
    main(["demo", "--out", "sample.txt"]),
    main(["scan", "sample.txt"]),
    main(["redact", "sample.txt", "--out", "r.txt", "--map", "m.json"]),
    main(["rehydrate", "r.txt", "--out", "back.txt", "--map", "m.json"]),
    main(["verify-receipt", "caesura_audit.jsonl"]),
]
window = ("tkinter", "_tkinter", "caesura_trace.ui")
loaded = sorted(name for name in sys.modules if name.startswith(window))
print("RESULT " + json.dumps({"codes": codes, "loaded": loaded}))
"""


def test_other_commands_do_not_load_the_window(tmp_path: Path) -> None:
    done = subprocess.run(
        [sys.executable, "-I", "-c", OTHER_COMMANDS_RUN, str(tmp_path)],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert done.returncode == 0, done.stderr
    line = [row for row in done.stdout.splitlines() if row.startswith("RESULT ")]
    result = json.loads(line[-1].removeprefix("RESULT "))
    assert result == {"codes": [0, 0, 0, 0, 0, 0], "loaded": []}


ALLOWED_SEND_REMOVAL = SEND_REMOVAL_SOURCE


def test_the_window_rule_allows_only_the_send_removal_in_app() -> None:
    assert ui_breaches(UI_DIR / "app.py", ALLOWED_SEND_REMOVAL) == []
    source = (UI_DIR / "app.py").read_text("utf-8")
    assert source.count('root.tk.call("rename", "send", "")') == 1


@pytest.mark.parametrize(
    ("relative", "source"),
    [
        ("presenter.py", ALLOWED_SEND_REMOVAL),
        ("app.py", ALLOWED_SEND_REMOVAL * 2),
        ("app.py", 'root.tk.call("rename", "send", "")\n'),
        ("app.py", ALLOWED_SEND_REMOVAL.replace("x11", "win32")),
        ("app.py", ALLOWED_SEND_REMOVAL.replace('"send", ""', '"send", "relay"')),
        ("app.py", ALLOWED_SEND_REMOVAL.replace('"send"', '"after"')),
        ("app.py", ALLOWED_SEND_REMOVAL.replace("tk.call(", "tk.eval(")),
        ("app.py", ALLOWED_SEND_REMOVAL.replace("root.tk", "other.tk")),
        ("app.py", ALLOWED_SEND_REMOVAL + '    root.tk.call("after", 1)\n'),
        ("app.py", ALLOWED_SEND_REMOVAL + 'else:\n    root.tk.call("after", 1)\n'),
        ("app.py", ALLOWED_SEND_REMOVAL + 'root.tk.call("after", 1)\n'),
        ("app.py", ALLOWED_SEND_REMOVAL + 'root.eval("after 1")\n'),
    ],
    ids=[
        "other-file",
        "twice",
        "unguarded",
        "other-system",
        "renamed-not-removed",
        "other-command",
        "eval",
        "other-root",
        "extra-call-in-guard",
        "else-branch",
        "call-after",
        "eval-after",
    ],
)
def test_the_window_rule_refuses_any_other_tcl_call(relative: str, source: str) -> None:
    assert ui_breaches(UI_DIR / relative, source) != []


@pytest.mark.parametrize(
    "source",
    [
        "root.bind('<Control-KeyPress>', 'exit')\n",
        "root.bind('<Control-KeyPress>', f'exit {code}')\n",
        "root.bind(sequence='<Key>', func='exit')\n",
        "root.bind_all('<Key>', 'exit')\n",
        "root.bind_class('Text', '<Key>', 'exit')\n",
        "text.tag_bind('finding', '<Button-1>', 'exit')\n",
        "ttk.Button(bar, text='Quit', command='exit')\n",
        "text.configure(xscrollcommand='exit')\n",
        "tk.Text(frame, yscrollcommand='exit')\n",
        "entry.configure(validatecommand='exit')\n",
        "entry.configure(invalidcommand='exit')\n",
        "combo.configure(postcommand='exit')\n",
        "button['command'] = 'exit'\n",
        "root.protocol('WM_DELETE_WINDOW', 'exit')\n",
        "root.wm_protocol('WM_DELETE_WINDOW', 'exit')\n",
        "root.protocol(name='WM_DELETE_WINDOW', func='exit')\n",
        "button.configure({'command': 'exit'})\n",
        "button.config(cnf={'command': 'exit'})\n",
        "ttk.Button(bar, {'text': 'Quit', 'command': f'exit {code}'})\n",
        "text.configure(**{'yscrollcommand': 'exit'})\n",
    ],
    ids=[
        "bind",
        "bind-f-string",
        "bind-keyword",
        "bind-all",
        "bind-class",
        "tag-bind",
        "command",
        "xscrollcommand",
        "yscrollcommand",
        "validatecommand",
        "invalidcommand",
        "postcommand",
        "command-item",
        "protocol",
        "wm-protocol",
        "protocol-keyword",
        "cnf-positional",
        "cnf-keyword",
        "cnf-widget",
        "cnf-unpacked",
    ],
)
def test_the_window_rule_refuses_a_tcl_script_string(source: str) -> None:
    assert ui_breaches(UI_DIR / "app.py", source) != []


def test_the_window_rule_allows_python_callbacks() -> None:
    source = (
        "root.bind('<Control-KeyPress>', self.on_key)\n"
        "ttk.Button(bar, text='Save', command=self.save)\n"
        "tk.Text(frame, yscrollcommand=scroll.set)\n"
        "button['text'] = 'Save'\n"
        "root.protocol('WM_DELETE_WINDOW', self.close)\n"
        "button.configure({'command': self.save, 'text': 'Save'})\n"
    )
    assert ui_breaches(UI_DIR / "app.py", source) == []
