"""Run the portable campaign CLI."""
import sys
from colonize_core.cli import main

if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    raise SystemExit(main())
