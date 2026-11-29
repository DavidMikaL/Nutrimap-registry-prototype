"""Import proposed links as unconfirmed guesses.

    python scripts/import_guesses.py [--db nutrimap.db] [data/guesses.csv]

Every link lands as a guess; the GUI is where a person confirms or rejects it.
"""

import argparse
import collections
import logging
import sys
from pathlib import Path

from nutrimap_registry_prototype import db, guesses

ROOT = Path(__file__).resolve().parent.parent
log = logging.getLogger("import_guesses")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("csv", type=Path, nargs="?", default=ROOT / "data" / "guesses.csv")
    parser.add_argument("--db", type=Path, default=ROOT / "nutrimap.db")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(message)s")

    conn = db.open_existing(args.db)
    try:
        with conn:
            result = guesses.import_guesses(conn, guesses.read(args.csv))
    finally:
        conn.close()
    log.info("%d linked as guesses, %d ingredients created, %d skipped",
             len(result["linked"]), result["ingredients_created"], len(result["skipped"]))
    for reason, count in collections.Counter(
            s["reason"].split(":")[0] for s in result["skipped"]).most_common():
        log.info("  skipped %d: %s", count, reason)
    return 0


if __name__ == "__main__":
    sys.exit(main())
