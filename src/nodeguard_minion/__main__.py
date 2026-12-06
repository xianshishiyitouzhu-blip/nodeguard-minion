"""Allow `python -m nodeguard_minion` execution."""

from .cli import main

if __name__ == "__main__":
    raise SystemExit(main())
