"""Kinds no country owns. A date of birth is read under the loaded packs'
date orders. A name is found only where the document labels it."""

from caesura_trace.core.packs import Pack

COMMON = Pack(name="COMMON", version=2, prefixed=False, kinds=("EMAIL", "DOB", "NAME"))
