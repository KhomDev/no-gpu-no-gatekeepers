import argparse, json, time, urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from verify import classify, graphql

TRACKER = "https://mitncpulse.dev/api/v1.json"
CLIENT = "licence-count/1.0"
BATCH = 30
WORKERS = 3
PROGRESS_EVERY = 3000


def tracker_list(saved):
    if saved:
        return json.loads(saved.read_text(encoding="utf-8"))
    request = urllib.request.Request(TRACKER, headers={"User-Agent": CLIENT})
    with urllib.request.urlopen(request, timeout=120) as answer:
        return json.load(answer)


def gather(confirmed, tracker):
    targets = {row["nameWithOwner"].lower(): (row["nameWithOwner"], row["path"]) for row in confirmed["confirmed"]}
    for row in tracker["repositories"]:
        if row["license"] == "MITNC" and not row["fork"]:
            targets.setdefault(row["name"].lower(), (row["name"], row["path"]))
    return sorted(targets.values())


def question(index, name, path):
    owner, repo = name.split("/")
    return (
        f"r{index}: repository(owner:{json.dumps(owner)}, name:{json.dumps(repo)}) {{ nameWithOwner isPrivate isFork createdAt stargazerCount "
        f"owner {{ login }} object(expression:{json.dumps('HEAD:' + path)}) {{ ... on Blob {{ text }} }} }}"
    )


def read_batch(targets, start):
    chunk = targets[start:start + BATCH]
    data = graphql("{" + " ".join(question(index, *target) for index, target in enumerate(chunk)) + "}")
    rows = []
    for index, (name, path) in enumerate(chunk):
        repo = data.get(f"r{index}")
        if not repo:
            rows.append({"name": name, "kind": "gone"})
            continue
        kind = classify((repo["object"] or {}).get("text")) or "none"
        rows.append({
            "name": repo["nameWithOwner"], "asked": name, "path": path, "kind": kind, "private": repo["isPrivate"], "fork": repo["isFork"],
            "created": repo["createdAt"], "stars": repo["stargazerCount"], "owner": repo["owner"]["login"],
        })
    if start % PROGRESS_EVERY == 0:
        print(f"  {start:,} of {len(targets):,} licence files opened and read", flush=True)
    return rows


def main():
    parser = argparse.ArgumentParser(description="Join verify.py's list with the public MITNC Pulse list and open every licence file on it.")
    parser.add_argument("confirmed", type=Path)
    parser.add_argument("--tracker", type=Path, help="a saved copy of the tracker's list; downloaded when left out")
    parser.add_argument("--limit", type=int, help="open only the first N files, for a quick test")
    parser.add_argument("--out", type=Path, required=True)
    options = parser.parse_args()
    targets = gather(json.loads(options.confirmed.read_text(encoding="utf-8")), tracker_list(options.tracker))[:options.limit]
    print(f"GATHERED: {len(targets):,} projects from GitHub's search and MITNC Pulse", flush=True)
    with ThreadPoolExecutor(WORKERS) as pool:
        rows = [row for batch in pool.map(lambda start: read_batch(targets, start), range(0, len(targets), BATCH)) for row in batch]
    options.out.write_text(json.dumps({"done": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "rows": rows}, ensure_ascii=False), encoding="utf-8")


if __name__ == "__main__":
    main()
