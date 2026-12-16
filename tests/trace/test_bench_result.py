"""The saved benchmark result names the dataset committed beside it."""

import json
from hashlib import sha256
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_saved_result_names_the_committed_dataset() -> None:
    data = (ROOT / "bench" / "data" / "cases.jsonl").read_bytes()
    assert b"\r" not in data
    saved = json.loads((ROOT / "bench" / "results" / "latest.json").read_bytes())
    assert saved["dataset"]["sha256"] == sha256(data).hexdigest()
