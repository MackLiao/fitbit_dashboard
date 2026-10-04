#!/usr/bin/env python3
"""Run the isolated, read-only Google Health OAuth schema diagnostic."""

from __future__ import annotations

import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
BACKEND_ROOT = PROJECT_ROOT / "backend"


def main() -> int:
    """Load the standalone backend module without the application runtime."""

    if str(BACKEND_ROOT) not in sys.path:
        sys.path.insert(0, str(BACKEND_ROOT))
    from app.google_probe import diagnostic_main

    return diagnostic_main()


if __name__ == "__main__":
    raise SystemExit(main())
