"""Generate a SYNTHETIC text sample without touching global random state."""

import random
from collections.abc import Callable

from caesura_trace.core import checksums


def demo_text(seed: int) -> str:
    """Keep the first draw accepted by each checksum validator."""
    rng = random.Random(seed)

    def draw(width: int, valid: Callable[[str], bool], prefix: str = "") -> str:
        while True:
            digits = f"{rng.randrange(10**width):0{width}d}"
            if valid(prefix + digits):
                return prefix + digits

    return (
        "SYNTHETIC\n"
        f"TFN: {draw(9, checksums.valid_tfn)}\n"
        f"ABN: {draw(11, checksums.valid_abn)}\n"
        f"ACN: {draw(9, checksums.valid_acn)}\n"
        f"Medicare: {draw(10, checksums.valid_medicare)}\n"
        f"IHI: {draw(10, checksums.valid_ihi, '800360')}\n"
        f"Email: demo{rng.randrange(10**6)}@example.com\n"
    )
