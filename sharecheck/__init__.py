"""Audit per-fact allocations under a fixed relation snapshot."""

from .contract import clarify, reference, shares
from .data import Candidate, Snapshot, Work, load_candidates, read_snapshot, snapshot
from .evaluate import audit, bench
from .probe import probe
from .sqlite_runner import Unsupported, materialize

__version__ = "1.0.0"
__all__ = ["Candidate", "Snapshot", "Work", "Unsupported", "audit", "bench", "clarify",
           "load_candidates", "materialize", "probe", "read_snapshot", "reference", "shares",
           "snapshot"]
