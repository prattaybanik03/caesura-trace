"""Refresh marked benchmark figures in public documents."""

import argparse
import json
import math
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PUBLIC_FILES = ("README.md", "docs/index.html")
RESULT = "bench/results/latest.json"
MARKER = re.compile(
    r"<!--\s*result:\s*(?P<ref>.*?)\s*-->(?P<text>.*?)<!--\s*/result\s*-->"
)
STRAY = re.compile(r"<!--\s*/?\s*result\b")
UNITS = {"ms": " ms", "s": " s"}


def _value(data: object, path: str) -> int | float:
    for part in path.split("."):
        if isinstance(data, list) and part.isdecimal():
            data = data[int(part)]
        elif isinstance(data, dict):
            data = data[part]
        else:
            raise ValueError("invalid path")
    if type(data) is int or (type(data) is float and math.isfinite(data)):
        return data
    raise ValueError("expected a finite number")


def _format(value: int | float, suffix: str) -> str:
    spec, unit = suffix.strip(), ""
    if spec in UNITS:
        spec, unit = "", UNITS[spec]
    elif " " in spec:
        spec, name = spec.rsplit(" ", 1)
        unit = UNITS[name]
    return format(value, spec.strip()) + unit if spec else str(value) + unit


def render(source: str, load: "Result") -> str:
    def replace(match: re.Match[str]) -> str:
        reference = match["ref"]
        try:
            target, _, suffix = reference.replace(r"\|", "|").partition("|")
            file, _, dotted = target.strip().partition("#")
            dotted = dotted.strip()
            if file.strip().replace("\\", "/") != RESULT or not dotted:
                raise ValueError("invalid result reference")
            figure = _format(_value(load.data(), dotted), suffix)
        except (IndexError, KeyError, OSError, ValueError) as error:
            raise ValueError(f"cannot render marker {reference}: {error}") from None
        start, end = match.span("text")
        offset = match.start()
        return match[0][: start - offset] + figure + match[0][end - offset :]

    lines = source.splitlines(keepends=True)
    if any(STRAY.search(MARKER.sub("", line)) for line in lines):
        raise ValueError("unpaired result marker")
    return "".join(MARKER.sub(replace, line) for line in lines)


class Result:
    def __init__(self) -> None:
        self._data: object = None

    def data(self) -> object:
        if self._data is None:
            item = json.loads((ROOT / RESULT).read_text(encoding="utf-8"))
            if (
                not isinstance(item, dict)
                or not {"command", "commit", "generated_at"} <= item.keys()
            ):
                raise ValueError("result is missing provenance")
            self._data = item
        return self._data


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    result = Result()
    changes = {}
    try:
        for name in PUBLIC_FILES:
            source = (ROOT / name).read_bytes().decode("utf-8")
            updated = render(source, result)
            if updated != source:
                changes[name] = updated
        for name, document in changes.items():
            if args.check:
                print(
                    f"{name}: benchmark figures differ from the saved result",
                    file=sys.stderr,
                )
            else:
                (ROOT / name).write_bytes(document.encode("utf-8"))
    except (OSError, ValueError) as error:
        print(error, file=sys.stderr)
        return 1
    return int(args.check and bool(changes))


if __name__ == "__main__":
    sys.exit(main())
