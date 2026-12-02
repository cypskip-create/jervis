"""Jervis Local Trading Control Center, MT5 Report Analytics, and Trading Journal.

Standalone read-only MT5 companion web dashboard. Does not modify or interfere
with running MT5 Expert Advisors or Python trading bots.
"""

from .analytics import build_journal_summary, compute_mt5_report
from .storage import DashboardStore

__all__ = [
    "DashboardStore",
    "build_journal_summary",
    "compute_mt5_report",
]
