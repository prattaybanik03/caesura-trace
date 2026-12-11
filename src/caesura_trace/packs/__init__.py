"""The packs this build loads by default."""

from caesura_trace.core.packs import Pack, check_packs
from caesura_trace.packs.au import AU
from caesura_trace.packs.common import COMMON

DEFAULT_PACKS: tuple[Pack, ...] = check_packs((AU, COMMON))

__all__ = ["AU", "COMMON", "DEFAULT_PACKS"]
