"""Run the portable project CLI."""
import sys
from swarm_core.cli import main

if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    raise SystemExit(main())
