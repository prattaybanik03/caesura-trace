"""Kinds no country owns. A date of birth is read under the loaded packs'
date orders."""

from caesura_trace.core.packs import Pack

COMMON = Pack(name="COMMON", version=1, prefixed=False, kinds=("EMAIL", "DOB"))
