"""Verify benchmark rendering and the offline page resource boundary."""

import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TARGET = "bench/results/latest.json"


def _render(directory: Path, *flags: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "scripts/render_results.py", *flags],
        cwd=directory,
        capture_output=True,
        text=True,
        timeout=15,
    )


def test_format_check_tamper_and_missing_path(tmp_path: Path) -> None:
    for name in ("docs", "scripts", "bench/results"):
        (tmp_path / name).mkdir(parents=True)
    shutil.copyfile(
        ROOT / "scripts/render_results.py", tmp_path / "scripts/render_results.py"
    )
    readme, page = tmp_path / "README.md", tmp_path / "docs/index.html"
    windows_ref = r"bench\results\latest.json # runs.2 \| d"
    readme.write_text(
        f"<!-- result: {windows_ref} -->pending<!-- /result -->", encoding="utf-8"
    )
    (tmp_path / TARGET).write_text(
        json.dumps(
            {
                "command": "benchmark",
                "commit": "a" * 40,
                "generated_at": "test",
                "runs": [0.5, 12.675, 40],
            }
        ),
        encoding="utf-8",
    )

    def marker(ref: str, text: str) -> str:
        return f"<!-- result: {TARGET}#{ref} -->{text}<!-- /result -->"

    source = "\n".join(
        marker(ref, "pending") for ref in ("runs.0", "runs.1|.1f ms", r"runs.2\|d")
    )
    page.write_text(source, encoding="utf-8")
    assert _render(tmp_path).returncode == 0
    assert readme.read_text(encoding="utf-8").endswith("-->40<!-- /result -->")
    rendered = page.read_text(encoding="utf-8")
    assert marker("runs.0", "0.5") in rendered
    assert marker("runs.1|.1f ms", "12.7 ms") in rendered
    assert marker(r"runs.2\|d", "40") in rendered
    assert _render(tmp_path, "--check").returncode == 0
    page.write_text(rendered.replace(">0.5<", ">0.4<"), encoding="utf-8")
    assert _render(tmp_path, "--check").returncode == 1
    page.write_text(rendered.replace("runs.0", "runs.missing"), encoding="utf-8")
    missing = _render(tmp_path)
    assert missing.returncode == 1
    assert f"{TARGET}#runs.missing" in missing.stderr
    page.write_text(rendered.replace("result: ", "result:\n"), encoding="utf-8")
    malformed = _render(tmp_path)
    assert malformed.returncode == 1
    assert "unpaired result marker" in malformed.stderr


def test_page_loads_no_external_resources() -> None:
    source = (ROOT / "docs/index.html").read_text(encoding="utf-8")
    assert not re.search(r"(?i)\b(?:src|srcset)\s*=|@import|url\s*\(|<link\b", source)
    assert not re.search(r"(?i)<(?:iframe|script|object|embed|base)\b", source)
    assert not re.search(r"(?i)<(?!a\b)[^>]+\bhref\s*=", source)
    assert "default-src 'none'" in source
