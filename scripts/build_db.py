"""Build or update the project database from the files in data/.

    python scripts/build_db.py [--db nutrimap.db] [--data data]

Creates the database if it does not exist. Running it again re-imports every source that
has a file and keeps ingredients, links and decisions. A missing file is skipped.
"""

import argparse
import logging
import sys
from pathlib import Path

from nutrimap_registry_prototype import db, importer, sources
from nutrimap_registry_prototype.readers import bls, usda_csv

ROOT = Path(__file__).resolve().parent.parent
log = logging.getLogger("build_db")


def newest(folder: Path, pattern: str) -> Path | None:
    """The newest release, going by the date in the file name."""
    found = sorted(folder.glob(pattern))
    return found[-1] if found else None


def plan(data: Path):
    """(source key, file or None, function that reads it)."""
    usda = data / "usda"
    return [
        (sources.BLS.key, data / "bls" / "BLS_4_0_Daten_2025_DE.xlsx", bls.read),
        (sources.USDA_FOUNDATION.key, newest(usda, "*foundation_food_csv*.zip"),
         lambda p: usda_csv.read(p, usda_csv.FOUNDATION)),
        (sources.USDA_SR_LEGACY.key, newest(usda, "*sr_legacy_food_csv*.zip"),
         lambda p: usda_csv.read(p, usda_csv.SR_LEGACY)),
    ]


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--db", type=Path, default=ROOT / "nutrimap.db")
    parser.add_argument("--data", type=Path, default=ROOT / "data")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(message)s")

    conn = db.open_existing(args.db) if args.db.exists() else db.create(args.db)
    try:
        for key, path, read in plan(args.data):
            if path is None or not path.exists():
                log.warning("%s: no file found in %s, skipped", key, args.data)
                continue
            log.info("%s: reading %s", key, path.name)
            importer.import_records(conn, key, read(path))
    finally:
        conn.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
