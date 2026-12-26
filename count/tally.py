import argparse, json
from collections import Counter
from pathlib import Path

LICENCE_BORN = "2026-12-19"
LICENCE_AUTHORS = "the-shop/"


def real_projects(rows):
    kept = {}
    for row in rows:
        if row["kind"][:3] not in ("1.0", "1.1") or row["private"] or row["fork"] or row["name"].lower().startswith(LICENCE_AUTHORS):
            continue
        kept[row["name"].lower()] = row
    return list(kept.values())


def main():
    parser = argparse.ArgumentParser(description="Count the projects that wider.py confirmed.")
    parser.add_argument("wider", type=Path)
    rows = json.loads(parser.parse_args().wider.read_text(encoding="utf-8"))["rows"]
    real = real_projects(rows)
    versions = Counter(row["kind"][:3] for row in real)
    older = sum(row["created"][:10] < LICENCE_BORN for row in real)
    print(f"GATHERED: {len(rows):,}")
    print(f"DIDN'T HOLD UP: {len(rows) - len(real):,}")
    print(f"REAL: {len(real):,}   version 1.0: {versions['1.0']:,}   version 1.1: {versions['1.1']:,}")
    print(f"OWNERS: {len({row['owner'].lower() for row in real}):,}")
    print(f"OLDER THAN THE LICENCE: {older:,}   oldest: {min(row['created'] for row in real)[:10]}")


if __name__ == "__main__":
    main()
