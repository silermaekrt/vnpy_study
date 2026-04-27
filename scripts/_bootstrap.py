from __future__ import annotations

import sys
from pathlib import Path


def bootstrap_src_path() -> None:
    """
    Add project root to sys.path so that
        from src.veighna1_trader.persistence.writer import ...
    resolves correctly (Python finds ROOT/src/veighna1_trader).

    run_live.py already added ROOT, so this function is a no-op when
    called from a script that already set up the path.
    """
    root = Path(__file__).resolve().parents[1]
    if str(root) not in sys.path:
        sys.path.insert(0, str(root))
