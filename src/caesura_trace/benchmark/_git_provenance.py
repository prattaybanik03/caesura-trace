"""Read checkout provenance with fixed, read-only Git commands."""

import os
import shutil
import subprocess
from pathlib import Path
from typing import Literal

Probe = Literal["config", "root", "commit", "index", "status"]
_COMMANDS: dict[Probe, tuple[str, ...]] = {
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


class ProvenanceError(ValueError):
    """The local Git checkout could not be verified."""


def _git_executable(checkout: Path) -> Path:
    name = "git.exe" if os.name == "nt" else "git"
    search = os.pathsep.join(
        entry
        for entry in os.get_exec_path()
        if Path(entry).is_absolute() and not entry.replace("\\", "/").startswith("//")
    )
    found = shutil.which(name, path=search)
    if found is not None:
        path = Path(found)
        if path.is_absolute() and path.name.lower() == name:
            resolved = path.resolve()
            if not resolved.as_posix().startswith("//") and not resolved.is_relative_to(
                checkout
            ):
                return resolved
    raise ProvenanceError("benchmark requires Git from the local executable path")


def _git(probe: Probe, cwd: Path) -> str:
    env = {
        key: value
        for key, value in os.environ.items()
        if not key.upper().startswith("GIT_")
    }
    env.update(
        GIT_ALLOW_PROTOCOL="",
        GIT_ATTR_NOSYSTEM="1",
        GIT_CONFIG_GLOBAL=os.devnull,
        GIT_NO_LAZY_FETCH="1",
        GIT_NO_REPLACE_OBJECTS="1",
        GIT_CONFIG_NOSYSTEM="1",
        GIT_OPTIONAL_LOCKS="0",
        GIT_TERMINAL_PROMPT="0",
    )
    git = _git_executable(cwd)
    try:
        result = subprocess.run(
            [
                str(git),
                "--no-pager",
                "-c",
                "core.fsmonitor=false",
                "-c",
                f"core.attributesfile={os.devnull}",
                "-c",
                f"core.excludesfile={os.devnull}",
                *_COMMANDS[probe],
            ],
            executable=git,
            cwd=cwd,
            env=env,
            capture_output=True,
            check=True,
            timeout=15,
            encoding="utf-8",
        )
    except (OSError, UnicodeError, subprocess.SubprocessError):
        raise ProvenanceError("could not read benchmark Git provenance") from None
    return result.stdout.strip()


def _metadata_path(parent: Path, name: str) -> Path:
    if not name or name.replace("\\", "/").startswith("//"):
        raise ProvenanceError("benchmark requires local Git metadata")
    path = (parent / name).resolve()
    if path.as_posix().startswith("//"):
        raise ProvenanceError("benchmark requires local Git metadata")
    return path


def _check_repository(checkout: Path) -> None:
    git_dir = _metadata_path(checkout, ".git")
    try:
        if git_dir.is_file():
            prefix, sep, name = (
                git_dir.read_text(encoding="utf-8").strip().partition(": ")
            )
            if prefix != "gitdir" or not sep:
                raise ProvenanceError("benchmark requires local Git metadata")
            git_dir = _metadata_path(checkout, name)
        common = git_dir / "commondir"
        if common.exists():
            git_dir = _metadata_path(
                git_dir, common.read_text(encoding="utf-8").strip()
            )
        objects = _metadata_path(git_dir, "objects/info")
        if any((objects / name).exists() for name in ("alternates", "http-alternates")):
            raise ProvenanceError(
                "benchmark requires a self-contained Git object store"
            )
    except (OSError, UnicodeError):
        raise ProvenanceError("could not read benchmark Git metadata") from None


def read_provenance() -> tuple[Path, str, bool]:
    checkout = Path(__file__).resolve().parents[3]
    if not Path.cwd().resolve().is_relative_to(checkout):
        raise ProvenanceError("run the benchmark from its editable source checkout")
    _check_repository(checkout)
    config = (
        line.partition("\t")[2]
        for line in _git("config", checkout).lower().splitlines()
        if line.startswith(("local\t", "worktree\t"))
    )
    # A checkout's own config must not enable external filters or load more config.
    external_paths = {"core.attributesfile", "core.excludesfile", "core.worktree"}
    if any(
        key in external_paths
        or key.startswith(("filter.", "include.", "includeif."))
        or key == "extensions.partialclone"
        or (key.startswith("remote.") and key.endswith(".promisor"))
        for key in config
    ):
        raise ProvenanceError("benchmark Git configuration includes external settings")
    if Path(_git("root", checkout)).resolve() != checkout:
        raise ProvenanceError("run the benchmark from its editable source checkout")
    index = _git("index", checkout).split("\0")
    if any(
        entry and (entry[0].islower() or entry[0] == "S" or entry[2:8] == "160000")
        for entry in index
    ):
        raise ProvenanceError("benchmark requires a fully checked-out Git index")
    commit = _git("commit", checkout)
    return checkout, commit, bool(_git("status", checkout))
