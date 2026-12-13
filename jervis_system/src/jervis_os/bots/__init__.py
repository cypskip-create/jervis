"""Jervis Isolated Bots Lab — Standalone Paper-First Autonomous Bots.

100% isolated from the 3 live MT5 EAs (JervisMultiMarketEA, JervisNasdaqEA, JarvisScalperEA).
Every bot starts in strictly PAPER mode (armed=False), persists its own SQLite ledger,
passes every entry through the Deterministic Wall, and tracks graduation readiness before
any strategy is ever promoted to the mainboard.
"""
