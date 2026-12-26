import argparse, json, subprocess, time
from pathlib import Path

QUERIES = {"1.0": '"MITNC-1.0" filename:LICENSE', "1.1": '"MITNC-1.1" filename:LICENSE'}
SEARCH_CAP = 1000
PAGE = 100
SEARCH_PAUSE_SECONDS = 7
BATCH = 40
MAX_FILE_BYTES = 400_000


def gh(args, payload=None, tries=6):
    for attempt in range(tries):
        run = subprocess.run(["gh", "api", *args], input=payload, capture_output=True, text=True, encoding="utf-8")
        if run.stdout.strip().startswith("{") and (run.returncode == 0 or '"data"' in run.stdout):
            return json.loads(run.stdout)
        time.sleep(20 * (attempt + 1))
    raise RuntimeError(run.stderr[:300])


def search(query, page=1):
    time.sleep(SEARCH_PAUSE_SECONDS)
    return gh(["-X", "GET", "search/code", "-f", f"q={query}", "-f", f"per_page={PAGE}", "-f", f"page={page}"])


def collect(query, low, high, found, gaps):
    ranged = f"{query} size:{low}..{high}"
    first = search(ranged)
    total = first["total_count"]
    if total > SEARCH_CAP and high > low:
        middle = (low + high) // 2
        collect(query, low, middle, found, gaps)
        collect(query, middle + 1, high, found, gaps)
        return
    if total > SEARCH_CAP:
        gaps.append({"size": low, "total": total})
    items, page = first["items"], 1
    while items:
        for item in items:
            found.setdefault(item["repository"]["full_name"], []).append(item["path"])
        page += 1
        if (page - 1) * PAGE >= min(total, SEARCH_CAP):
            break
        items = search(ranged, page)["items"]
    print(f"  licence files of {low:,} to {high:,} bytes: {total:,} matches, {len(found):,} projects so far", flush=True)


def describe(names):
    rows = []
    for start in range(0, len(names), BATCH):
        chunk = names[start:start + BATCH]
        parts = []
        for index, name in enumerate(chunk):
            owner, repo = name.split("/")
            parts.append(
                f'r{index}: repository(owner:"{owner}", name:"{repo}") {{ nameWithOwner isPrivate stargazerCount createdAt isFork '
                f'description primaryLanguage {{ name }} owner {{ login }} defaultBranchRef {{ target {{ ... on Commit {{ history {{ totalCount }} }} }} }} }}'
            )
        data = gh(["graphql", "--input", "-"], json.dumps({"query": "{" + " ".join(parts) + "}"}))["data"]
        rows += [row for row in data.values() if row and not row["isPrivate"]]
    return rows


def main():
    parser = argparse.ArgumentParser(description="Count public GitHub repositories whose LICENSE file mentions MITNC.")
    parser.add_argument("--out", type=Path, required=True)
    out = parser.parse_args().out
    result = {"started": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "gaps": {}}
    found = {}
    for version, query in QUERIES.items():
        print(f"Searching GitHub for {query}", flush=True)
        found[version], gaps = {}, []
        collect(query, 0, MAX_FILE_BYTES, found[version], gaps)
        result["gaps"][version] = gaps
    result["repos"] = describe(sorted(set().union(*found.values())))
    public = {row["nameWithOwner"] for row in result["repos"]}
    result["paths"] = {version: {name: paths for name, paths in names.items() if name in public} for version, names in found.items()}
    out.write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"FOUND: {len(result['repos']):,} public projects", flush=True)


main()
