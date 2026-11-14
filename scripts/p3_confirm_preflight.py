"""Check that every configuration key the ADR 0005 chain uses exists; exit 1 if not.

Usage: python scripts/p3_confirm_preflight.py
"""

import sys

from golge.cotrend.preflight import REQUIRED, missing


def main() -> None:
    """Print the missing keys, or how many were checked."""
    absent = missing()
    if absent:
        print("preflight FAILED: missing configuration keys:")
        for item in absent:
            print(f"  {item}")
        sys.exit(1)
    n = sum(len(keys) for sections in REQUIRED.values() for keys in sections.values())
    print(f"preflight ok: {n} configuration keys in {len(REQUIRED)} files present")


if __name__ == "__main__":
    main()
