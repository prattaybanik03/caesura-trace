"""Packs: the kind keys a scan may report, and the policy version they make.

Pure, and it names no pack and no country: the packs themselves live in
``caesura_trace.packs``. Adding a pack is a new file there, or in a test,
with no change here.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Annotated, Literal

from pydantic import Field, StringConstraints

from caesura_trace.core.models import Frozen, KindKey

RULES_VERSION = "trace-0.3"  # the core's own rules; bump on any change to them


class Pack(Frozen):
    name: Annotated[str, StringConstraints(pattern=r"^[A-Z][A-Z0-9]*$", max_length=12)]
    version: int = Field(ge=1)  # bump on any change to the pack's rules
    kinds: tuple[KindKey, ...]  # declared order; also the last overlap tie-break
    prefixed: bool = True  # every key starts with f"{name}_" (a country pack)
    date_orders: tuple[Literal["DMY", "MDY", "YMD"], ...] = ()  # how it reads dates


def check_packs(packs: Sequence[Pack]) -> tuple[Pack, ...]:
    """The packs sorted by name, after checking they can be loaded together.

    Raises ValueError on a pack name loaded twice, a kind key declared twice,
    or a prefixed pack's key without its prefix. The message names the pack
    and the key only.
    """
    ordered = tuple(sorted(packs, key=lambda pack: pack.name))
    names: set[str] = set()
    owners: dict[str, str] = {}
    for pack in ordered:
        if pack.name in names:
            raise ValueError(f"pack {pack.name} is loaded twice")
        names.add(pack.name)
        for key in pack.kinds:
            if pack.prefixed and not key.startswith(f"{pack.name}_"):
                raise ValueError(
                    f"pack {pack.name} declares {key}, which lacks its prefix "
                    f"{pack.name}_"
                )
            if key in owners:
                raise ValueError(
                    f"kind {key} is declared twice: by pack {owners[key]} and by "
                    f"pack {pack.name}"
                )
            owners[key] = pack.name
    return ordered


def policy_version(packs: Sequence[Pack]) -> str:
    """The rules version, then "+NAME-VERSION" per pack in name order.

    For example "trace-0.3+AU-2+COMMON-2". The grammar is fixed, because
    receipts record it: ^trace-[0-9]+\\.[0-9]+(\\+[A-Z][A-Z0-9]*-[0-9]+)+$
    """
    return RULES_VERSION + "".join(
        f"+{pack.name}-{pack.version}" for pack in check_packs(packs)
    )


def kind_order(packs: Sequence[Pack]) -> tuple[str, ...]:
    """Every key, pack by pack in name order, each pack's in declared order."""
    return tuple(key for pack in check_packs(packs) for key in pack.kinds)
