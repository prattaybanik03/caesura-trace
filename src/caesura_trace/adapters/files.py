"""Local file checks and writes shared by the command line and the window.

Every message raised here is set by this module and holds no value read
from a file, so a caller may show it as it is.
"""

from __future__ import annotations

import os
import unicodedata
from collections.abc import Callable, Iterator, Sequence
from contextlib import ExitStack, contextmanager, suppress
from itertools import combinations
from pathlib import Path
from shutil import copyfileobj
from tempfile import NamedTemporaryFile


class SafeError(Exception):
    """A diagnostic whose message is set by this package and holds no value."""


class RecoveryError(SafeError):
    """A staged recovery map must be retained."""


class MapExists(SafeError):
    """A map file appeared after the checks ran; nothing was written."""


def check_local_paths(*paths: str | None) -> None:
    if any(
        path is not None and path.replace("\\", "/").startswith("//") for path in paths
    ):
        raise SafeError("network and device paths are refused")


def check_distinct(paths: Sequence[Path], source: os.stat_result | None = None) -> None:
    """Refuse two names for one file among paths.

    source is the status of an ordinary file read as standard input, if any:
    no path may name it either.
    """
    if os.name == "nt" and any(
        part != ".." and (part.endswith((" ", ".")) or ":" in part)
        for path in paths
        for part in path.parts
        if part != path.anchor
    ):
        raise SafeError("use ordinary file names without trailing spaces or dots")
    if source is not None:
        for path in paths:
            with suppress(FileNotFoundError):
                if os.path.samestat(source, path.stat()):
                    raise SafeError("stdin and its destination must be different files")
    # New destinations cannot be checked with samefile yet. Treat case and
    # canonical Unicode variants as aliases even on case-sensitive volumes.
    names = [
        unicodedata.normalize("NFC", str(path.resolve()).casefold()) for path in paths
    ]
    for (left, a), (right, b) in combinations(zip(paths, names, strict=True), 2):
        same = a == b
        if not same:
            with suppress(FileNotFoundError):
                same = left.samefile(right)
        if same:
            raise SafeError("input, output, map and receipt must be different files")


def check_new_paths(paths: Sequence[Path], check: Callable[[], None]) -> None:
    """Run check while every path exists, creating empty probes as needed.

    Some aliases (such as short names) only exist once the filesystem has
    assigned a name. Probe with empty files before publishing any values.
    """
    with ExitStack() as cleanup:
        for path in paths:
            try:
                probe = path.open("xb")
            except FileExistsError:
                continue
            cleanup.callback(path.unlink)
            probe.close()
        check()


def leftover_warning(*paths: Path) -> str | None:
    """Report staging files an interrupted run left behind, by count only."""
    folders = {path.resolve().parent for path in paths}
    count = 0
    for folder in folders:
        with suppress(OSError):
            count += sum(1 for item in folder.glob(".caesura-*") if item.is_file())
    if not count:
        return None
    noun = "file" if count == 1 else "files"
    return (
        f"found {count} leftover .caesura- {noun} next to the output or map "
        "from an interrupted run; they may hold original values: delete them"
    )


@contextmanager
def staged(path: Path, data: bytes | None) -> Iterator[Path]:
    """A staging file beside path holding data, or a copy of path if None."""
    temp = None
    try:
        with NamedTemporaryFile(
            dir=path.parent, prefix=".caesura-", delete=False
        ) as stream:
            temp = Path(stream.name)
            if data is None:
                with path.open("rb") as source:
                    copyfileobj(source, stream)
            else:
                stream.write(data)
        try:
            yield temp
        except RecoveryError:
            if data is None:
                temp = None
            raise
    finally:
        if temp is not None:
            with suppress(OSError):
                temp.unlink(missing_ok=True)


def publish(target: Path, data: bytes) -> None:
    """Write data to target through a staging file beside it."""
    with staged(target, data) as temp:
        temp.replace(target)


def publish_pair(
    out: Path, map_path: Path, text: str, map_data: bytes, *, force: bool
) -> None:
    """Write the output and its map together, or neither.

    With force, an existing map is kept in a staging copy until the output
    is in place. Without it, a map that appears meanwhile raises MapExists.
    """
    with (
        staged(out, text.encode("utf-8")) as staged_out,
        staged(map_path, map_data) as staged_map,
    ):
        if force and map_path.exists():
            with staged(map_path, None) as backup:
                try:
                    staged_map.replace(map_path)
                    staged_out.replace(out)
                except (OSError, KeyboardInterrupt):
                    # An interrupt may arrive just after a successful rename.
                    # Only undo the map if the output has not moved yet.
                    try:
                        if staged_out.exists() and not staged_map.exists():
                            backup.replace(map_path)
                    except (OSError, KeyboardInterrupt):
                        raise RecoveryError(
                            "output failed; find the previous map in a .caesura- file "
                            "next to the map"
                        ) from None
                    raise
        else:
            try:
                if os.name == "nt":
                    staged_map.rename(map_path)
                else:
                    map_path.hardlink_to(staged_map)
            except FileExistsError:
                raise MapExists("map file already exists") from None
            try:
                staged_out.replace(out)
            except (OSError, KeyboardInterrupt):
                if staged_out.exists():
                    map_path.unlink()
                raise
