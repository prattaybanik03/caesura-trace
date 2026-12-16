"""SYNTHETIC: reserved example domains and ACMA drama numbers only.

Runs only where the benchmark extra and its model are installed; CI skips it.
"""

import random
import socket
from typing import NoReturn

import pytest
from bench.generate import field, phone

from caesura_trace.benchmark.presidio_baseline import load

pytest.importorskip("presidio_analyzer")


def refuse(*args: object, **kwargs: object) -> NoReturn:
    raise AssertionError("network use")


def test_presidio_scores_email_and_australian_phone_offline(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for name in ("socket", "create_connection", "getaddrinfo"):
        monkeypatch.setattr(socket, name, refuse)
    system, versions = load()
    assert {"EMAIL", "AU_PHONE"} <= set(system.kinds)
    assert "EMAIL_ADDRESS" not in system.ignored
    assert "PHONE_NUMBER" not in system.ignored
    rng = random.Random(49)
    email = field(rng, "EMAIL", 0, "qevix")
    mobile = phone(rng, 0)
    text = f"Email: {email} | Phone: {mobile}"
    found = {(s.kind, text[s.start : s.end]) for s in system.detect(text)}
    assert ("EMAIL", email) in found
    assert ("AU_PHONE", mobile) in found
    assert "bundled" in versions["presidio_email_suffixes"]
