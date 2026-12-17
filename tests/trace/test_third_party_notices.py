"""The notices script lists what the desktop app bundles, with licence texts."""

import os
import platform
import subprocess
import sys
from importlib.metadata import distribution
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "third_party_notices.py"


def _run(
    tmp_path: Path, *flags: str, first_on_path: Path | None = None
) -> tuple[subprocess.CompletedProcess[str], Path]:
    out = tmp_path / "THIRD_PARTY_NOTICES.txt"
    env = dict(os.environ)
    if first_on_path is not None:
        env["PYTHONPATH"] = str(first_on_path)
    done = subprocess.run(
        [sys.executable, str(SCRIPT), "--out", str(out), *flags],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
        env=env,
    )
    return done, out


def _heading(name: str) -> str:
    dist = distribution(name)
    return f"\n{dist.metadata['Name']} {dist.version}\n"


def _notices(tmp_path: Path) -> str:
    done, out = _run(tmp_path)
    assert done.returncode == 0, done.stderr
    return out.read_text(encoding="utf-8")


def test_lists_runtime_dependencies_with_their_licence_texts(tmp_path: Path) -> None:
    text = _notices(tmp_path)
    for name in ("caesura-trace", "pydantic", "pydantic-core"):
        assert _heading(name) in text
        dist = distribution(name)
        declared = dist.metadata.get_all("License-File") or []
        assert declared
        for file in declared:
            body = dist.read_text(f"licenses/{file}") or dist.read_text(file)
            assert body
            assert body.rstrip("\n") in text


def test_leaves_out_development_tools(tmp_path: Path) -> None:
    text = _notices(tmp_path)
    for name in ("pytest", "mypy", "ruff", "hypothesis"):
        assert _heading(name) not in text


def test_has_sections_for_python_tcl_tk_and_the_bootloader(tmp_path: Path) -> None:
    text = _notices(tmp_path)
    assert f"\nPython {platform.python_version()}\n" in text
    assert "PSF-2.0" in text
    assert "\nTcl/Tk " in text
    assert "BSD-style licence (TCL)" in text
    assert "\nPyInstaller bootloader" in text
    assert "GNU General Public License version 2 or later" in text


def test_writes_line_feeds_only(tmp_path: Path) -> None:
    done, out = _run(tmp_path)
    assert done.returncode == 0, done.stderr
    assert b"\r" not in out.read_bytes()


def test_strict_refuses_when_a_licence_text_is_missing(tmp_path: Path) -> None:
    # A PyInstaller with no licence file, found before any installed one.
    stand_in = tmp_path / "path" / "pyinstaller-0.0.dist-info"
    stand_in.mkdir(parents=True)
    (stand_in / "METADATA").write_text(
        "Metadata-Version: 2.1\nName: pyinstaller\nVersion: 0.0\n", encoding="utf-8"
    )
    done, out = _run(tmp_path, "--strict", first_on_path=stand_in.parent)
    assert done.returncode == 1
    assert "PyInstaller" in done.stderr
    assert not out.exists()


def test_refuses_a_project_that_is_not_installed(tmp_path: Path) -> None:
    done, out = _run(tmp_path, "--project", "not-a-bundled-project")
    assert done.returncode == 1
    assert "not installed" in done.stderr
    assert not out.exists()
