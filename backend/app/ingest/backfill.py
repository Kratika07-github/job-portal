"""
Recompute salary fields from the stored raw JSON: Postgres only.

On MongoDB the raw API answer is not stored (decision for the move), so there is nothing to recompute from.
Salary fields are set by each connector at fetch time; after a rule change the next fetch updates them.
"""

import sys


def main() -> int:
    print("Not available on MongoDB: raw job JSON is not stored. Salary fields update on the next fetch.")
    return 1


if __name__ == "__main__":
    sys.exit(main())
