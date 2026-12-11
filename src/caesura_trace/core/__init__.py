"""The pure core: no file, clock, network or environment access.

Everything the core needs from the outside world comes through a port in
``caesura_trace.core.ports``. The core never imports an adapter or a pack.
"""
