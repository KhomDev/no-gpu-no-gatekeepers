import argparse, json, re, subprocess, time
from collections import Counter
from pathlib import Path

BATCH = 25
TITLES = {
    "1.0": re.compile(r"^\W*MIT \+ NO CLAUDE License\W*\(MITNC-1\.0\)|SPDX-License-Identifier:\s*LicenseRef-MITNC-1\.0\b", re.I | re.M),
    "1.1": re.compile(r"^\W*MIT \+ No Capture License\W*\(MITNC-1\.1\)|SPDX-License-Identifier:\s*LicenseRef-MITNC-1\.1\b", re.I | re.M),
}
GRANT = re.compile(r"Excluded\s+Party", re.I)
DECLARED = re.compile(r"MITNC-(1\.[01])")
DECLARATION_MAX_CHARACTERS = 600
OTHER_LICENCE = re.compile(r"GPLNC|BYNC|GENERAL PUBLIC LICENSE|NO RUSSIA|Serio Public|LicenseRef-MITNC-1\.[01]-\w", re.I)
OPENING_CHARACTERS = 300
LICENCE_AUTHORS = "the-shop/"
PROGRESS_EVERY = 500


def graphql(query, tries=6):
    for attempt in range(tries):
        run = subprocess.run(["gh", "api", "graphql", "--input", "-"], input=json.dumps({"query": query}), capture_output=True, text=True, encoding="utf-8")
        if '"data"' in run.stdout:
            data = json.loads(run.stdout).get("data")
            if data:
                return data
        time.sleep(15 * (attempt + 1))
    raise RuntimeError(run.stderr[:300])


def fetch(targets):
    texts = {}
    for start in range(0, len(targets), BATCH):
        chunk = targets[start:start + BATCH]
        parts = []
        for index, (name, path) in enumerate(chunk):
            owner, repo = name.split("/")
            parts.append(
                f"r{index}: repository(owner:{json.dumps(owner)}, name:{json.dumps(repo)}) {{ isPrivate isArchived pushedAt "
                f"object(expression:{json.dumps('HEAD:' + path)}) {{ ... on Blob {{ text }} }} }}"
            )
        data = graphql("{" + " ".join(parts) + "}")
        for index, target in enumerate(chunk):
            texts[target] = data.get(f"r{index}")
        if len(texts) // PROGRESS_EVERY > start // PROGRESS_EVERY:
            print(f"  {len(texts):,} of {len(targets):,} licence files opened and read", flush=True)
    return texts


def classify(text):
    if not text:
        return None
    if not GRANT.search(text):
        declared = DECLARED.findall(text) if len(text) <= DECLARATION_MAX_CHARACTERS else []
        return f"{max(declared)} by link" if declared else None
    versions = [version for version, title in TITLES.items() if title.search(text)]
    if versions and not OTHER_LICENCE.search(text[:OPENING_CHARACTERS]):
        return versions[-1]
    return "other No Claude licence"


def main():
    parser = argparse.ArgumentParser(description="Open every LICENSE file found by census.py and keep the ones that really contain the terms.")
    parser.add_argument("census", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    options = parser.parse_args()
    census = json.loads(options.census.read_text(encoding="utf-8"))
    paths = {}
    for names in census["paths"].values():
        for name, found in names.items():
            paths.setdefault(name, set()).update(found)
    targets = sorted((name, path) for name, found in paths.items() for path in sorted(found, key=lambda p: (p.count("/"), p))[:3])
    texts = fetch(targets)
    rows = {row["nameWithOwner"]: row for row in census["repos"]}
    outcome, confirmed = Counter(), []
    for name, found in paths.items():
        seen = [(path, texts.get((name, path))) for path in found if (name, path) in texts]
        live = [(path, entry) for path, entry in seen if entry]
        if not live:
            outcome["gone"] += 1
            continue
        if name.startswith(LICENCE_AUTHORS):
            outcome["the licence's own repository"] += 1
            continue
        if live[0][1]["isPrivate"]:
            outcome["private, left out"] += 1
            continue
        kinds = {path: classify((entry.get("object") or {}).get("text")) for path, entry in live}
        kinds = {path: kind for path, kind in kinds.items() if kind}
        if not kinds:
            outcome["mentions it, not licensed under it"] += 1
            continue
        best = sorted(kinds, key=lambda p: p.count("/"))[0]
        outcome[kinds[best]] += 1
        opening = (dict(live)[best]["object"]["text"] or "")[:OPENING_CHARACTERS]
        confirmed.append({**rows.get(name, {"nameWithOwner": name}), "path": best, "opening": opening, "version": kinds[best], "root": "/" not in best, "pushedAt": live[0][1]["pushedAt"], "archived": live[0][1]["isArchived"]})
    options.out.write_text(json.dumps({"checked": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "outcome": outcome, "confirmed": confirmed}, ensure_ascii=False, indent=1), encoding="utf-8")
    real = Counter(row["version"][:3] for row in confirmed)
    total = real["1.0"] + real["1.1"]
    print(f"SOMETHING ELSE: {len(paths) - total:,}")
    print(f"REAL: {total:,}   version 1.0: {real['1.0']:,}   version 1.1: {real['1.1']:,}")


if __name__ == "__main__":
    main()
