"""The real adapters behind the core's ports."""

from caesura_trace.adapters.clock import SystemClock
from caesura_trace.adapters.null_ner import NullNer

__all__ = ["NullNer", "SystemClock"]
