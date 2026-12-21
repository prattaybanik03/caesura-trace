"""Write the third-party licence notices for the desktop app.

The notices list every distribution the app bundles: the project and the
runtime dependencies it pulls in, as installed in the running environment,
each with its version, licence and the licence files in its metadata. Fixed
sections follow for the Python runtime, Tcl/Tk and the PyInstaller bootloader,
with the licence texts this environment holds for them.

Run it with the interpreter the app is built from. With --strict it fails when
a licence text is missing, so a release never ships an incomplete file.
Standard library only.
"""

from __future__ import annotations

import argparse
import platform
import re
import sys
import sysconfig
from collections.abc import Iterator
from dataclasses import dataclass
from importlib.metadata import Distribution, PackageNotFoundError, distribution
from pathlib import Path

PROJECT = "caesura-trace"
RULE = "=" * 78
THIN = "-" * 78
REQUIREMENT = re.compile(r"\s*([A-Za-z0-9][A-Za-z0-9._-]*)\s*(?:\[([^\]]*)\])?")
EXTRA_MARKER = re.compile(r"""\bextra\s*==\s*["']([^"']+)["']""")
LICENCE_FILE = re.compile(r"(LICEN[CS]E|COPYING|NOTICE)", re.IGNORECASE)
PYTHON_LICENCES = "https://docs.python.org/3/license.html"
TCL_TK_LICENCE = "https://www.tcl-lang.org/software/tcltk/license.html"
PYINSTALLER_LICENCE = (
    "https://github.com/pyinstaller/pyinstaller/blob/develop/COPYING.txt"
)


@dataclass(frozen=True)
class Text:
    """One licence file: where it came from and what it says."""

    label: str
    body: str


@dataclass(frozen=True)
class Section:
    """One part of the app: a heading, what it is under, its licence files."""

    title: str
    lines: tuple[str, ...]
    texts: tuple[Text, ...]
    part: str


def normalise(name: str) -> str:
    """The comparable form of a distribution name."""
    return re.sub(r"[-_.]+", "-", name).lower()


def _requirements(dist: Distribution, extras: frozenset[str]) -> Iterator[str]:
    for line in dist.requires or ():
        spec, _, marker = line.partition(";")
        wanted = EXTRA_MARKER.findall(marker)
        if wanted and not extras.intersection(normalise(extra) for extra in wanted):
            continue
        match = REQUIREMENT.match(spec)
        if match is None:
            continue
        extra_text = match.group(2) or ""
        nested = ",".join(normalise(e) for e in extra_text.split(",") if e.strip())
        yield f"{match.group(1)}[{nested}]"


def bundled(project: str) -> list[Distribution]:
    """The project and every installed distribution its requirements reach.

    A requirement whose marker excludes this environment is not installed, so
    it is skipped; one that applies only to an extra nobody asked for is too.
    """
    found: dict[str, Distribution] = {}
    visited: set[str] = set()
    queue = [f"{project}[]"]
    while queue:
        entry = queue.pop()
        name, _, rest = entry.partition("[")
        extras = frozenset(e for e in rest.rstrip("]").split(",") if e)
        try:
            dist = distribution(name)
        except PackageNotFoundError:
            continue
        key = normalise(dist.metadata["Name"])
        seen = f"{key}[{','.join(sorted(extras))}]"
        if seen in visited:
            continue
        visited.add(seen)
        found[key] = dist
        queue.extend(_requirements(dist, extras))
    return [found[key] for key in sorted(found, key=lambda k: (k != project, k))]


def _licence(dist: Distribution) -> str:
    meta = dist.metadata
    expression = meta.get("License-Expression")
    if expression:
        return str(expression).strip()
    classifiers = [
        str(c).split("::")[-1].strip()
        for c in meta.get_all("Classifier") or []
        if str(c).startswith("License ::")
    ]
    declared = str(meta.get("License") or "").strip()
    if declared and "\n" not in declared and len(declared) <= 200:
        return declared
    if classifiers:
        return " / ".join(classifiers)
    return "not stated in the package metadata"


def _own_licence_files(dist: Distribution) -> list[str]:
    names = []
    for file in dist.files or ():
        parts = file.parts
        if not parts[0].endswith(".dist-info"):
            continue
        inside = parts[1:]
        if inside[:1] == ("licenses",):
            inside = inside[1:]
        if len(inside) == 1 and LICENCE_FILE.match(inside[0]):
            names.append("/".join(parts[1:]))
    return names


def licence_texts(dist: Distribution) -> tuple[Text, ...]:
    """The licence files a distribution's metadata holds, each read once."""
    candidates: list[str] = []
    for declared in dist.metadata.get_all("License-File") or []:
        candidates += [f"licenses/{declared}", str(declared)]
    candidates += _own_licence_files(dist)
    texts: list[Text] = []
    seen: set[str] = set()
    for candidate in candidates:
        body = dist.read_text(candidate)
        if body is None or not body.strip() or body in seen:
            continue
        seen.add(body)
        texts.append(Text(candidate.removeprefix("licenses/"), body))
    return tuple(texts)


def package(dist: Distribution) -> Section:
    """What the notices say about one bundled distribution."""
    name, version = str(dist.metadata["Name"]), dist.version
    lines = (f"Version: {version}", f"Licence: {_licence(dist)}")
    return Section(f"{name} {version}", lines, licence_texts(dist), name)


def _read(path: Path) -> str | None:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None


def python_runtime() -> Section:
    """The Python runtime, with its installation's licence file."""
    version = platform.python_version()
    lines = (
        "The app embeds the Python runtime and standard library, under the",
        "PSF-2.0 licence (Python Software Foundation License Version 2).",
        "The runtime's own licence file follows. It may also cover libraries",
        "compiled into this Python build; Python's documentation lists them",
        f"with their licences at {PYTHON_LICENCES}",
    )
    places = (
        Path(sys.base_prefix) / "LICENSE.txt",
        Path(sysconfig.get_path("stdlib")) / "LICENSE.txt",
        Path(sys.base_prefix) / "LICENSE",
    )
    texts: tuple[Text, ...] = ()
    for place in places:
        body = _read(place)
        if body and body.strip():
            texts = (Text(f"Python {version} LICENSE", body),)
            break
    return Section(f"Python {version}", lines, texts, "the Python runtime")


def tcl_tk() -> Section:
    """Tcl/Tk as this Python loads it, with the licence files beside it."""
    lines = (
        "The desktop window uses Tcl/Tk, under its BSD-style licence (TCL).",
        f"The licence is published at {TCL_TK_LICENCE}",
    )
    try:
        import tkinter
    except ImportError:
        return Section(
            "Tcl/Tk (not available)", lines, (), "Tcl/Tk (tkinter import failed)"
        )
    try:
        interpreter = tkinter.Tcl()
        version = str(interpreter.eval("info patchlevel"))
        library = Path(str(interpreter.eval("info library")))
    except tkinter.TclError:
        return Section(
            "Tcl/Tk (did not start)", lines, (), "Tcl/Tk (Tcl initialisation failed)"
        )
    # The macOS installer puts each licence beside the framework's Scripts
    # directory. Resolve the Resources symlink to select the matching version.
    resources = library.resolve().parent
    if library.name == "Scripts" and resources.match(
        "Tcl.framework/Versions/*/Resources"
    ):
        frameworks = resources.parents[3]
        version_dir = resources.parent.name
        notices: list[Text] = []
        for name in ("Tcl", "Tk"):
            framework = frameworks / f"{name}.framework"
            folder = framework / "Versions" / version_dir / "Resources"
            terms = _read(folder / "license.terms")
            if not terms or not terms.strip():
                return Section(
                    f"Tcl/Tk {version}", lines, (), f"Tcl/Tk ({name} framework)"
                )
            notices.append(Text(f"{framework.name}/license.terms", terms))
        return Section(f"Tcl/Tk {version}", lines, tuple(notices), "Tcl/Tk")
    places = [
        library / "license.terms",
        *sorted(library.parent.glob("t*/license.terms")),
    ]
    texts: list[Text] = []
    for place in places:
        body = _read(place)
        if body and body.strip() and body not in (t.body for t in texts):
            texts.append(Text(f"{place.parent.name}/{place.name}", body))
    part = "Tcl/Tk"
    if not texts:
        part += " (Tcl started but no usable license.terms was found)"
    return Section(f"Tcl/Tk {version}", lines, tuple(texts), part)


def bootloader() -> Section:
    """The PyInstaller bootloader, with PyInstaller's licence files if installed."""
    lines = (
        "The app starts through the PyInstaller bootloader. PyInstaller is",
        "under the GNU General Public License version 2 or later, with an",
        "exception that allows the compiled bootloader to be embedded in, and",
        "distributed with, programs under other licences.",
        f"The licence is published at {PYINSTALLER_LICENCE}",
    )
    try:
        dist = distribution("pyinstaller")
    except PackageNotFoundError:
        return Section("PyInstaller bootloader", lines, (), "PyInstaller")
    title = f"PyInstaller bootloader (PyInstaller {dist.version})"
    return Section(title, lines, licence_texts(dist), "PyInstaller")


def render(sections: list[Section]) -> str:
    """The notices file."""
    out = [
        "THIRD-PARTY NOTICES",
        "",
        "The Caesura Trace desktop app bundles the software below. Each part",
        "keeps its own licence, which this file reproduces where the build",
        "environment holds the text.",
    ]
    for section in sections:
        out += ["", RULE, section.title, RULE, *section.lines]
        if not section.texts:
            out.append("No licence file for it was found where this file was made.")
        for text in section.texts:
            out += ["", THIN, f"File: {text.label}", THIN, text.body.rstrip("\n")]
    return "\n".join(out) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", required=True, type=Path, help="file to write")
    parser.add_argument("--project", default=PROJECT, help="the bundled project")
    parser.add_argument(
        "--strict", action="store_true", help="fail when any licence text is missing"
    )
    args = parser.parse_args(argv)
    try:
        distribution(args.project)
    except PackageNotFoundError:
        print(f"error: {args.project} is not installed here", file=sys.stderr)
        return 1
    sections = [package(dist) for dist in bundled(normalise(args.project))]
    sections += [python_runtime(), tcl_tk(), bootloader()]
    gaps = [section.part for section in sections if not section.texts]
    if args.strict and gaps:
        for part in gaps:
            print(f"error: no licence file found for {part}", file=sys.stderr)
        return 1
    args.out.write_text(render(sections), encoding="utf-8", newline="\n")
    print(f"wrote {args.out} ({len(sections)} sections)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
