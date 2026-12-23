"""Stage 1: Inspect local repository clones, optionally fast-forward clean branches,
detect fork/upstream remotes, and detect locally available CPU toolchains.

Writes: <state_dir>/repos.json (schema_type="repos")
"""

from __future__ import annotations

import argparse
import json
import sys
import threading
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

_SCRIPTS_DIR = Path(__file__).resolve().parent
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

from _common import (
    DEFAULT_STATE_DIR,
    MAX_PARALLEL,
    CommandRunner,
    PipelineError,
    StateError,
    detect_fork_remote,
    detect_gh_user,
    detect_toolchains,
    ensure_state_dir,
    resolve_contained_path,
    run_cmd,
    use_utf8_output,
    validate_repo_slug,
    write_json_atomic,
)

VALID_ECOSYSTEMS = {"cpp", "python", "go", "node", "rust", "mixed"}
VALID_OUTSIDE_POLICIES = {"open", "restricted", "maintainer_approval"}
VALID_REVIEW_POLICIES = {"open", "no_unsolicited_agent_reviews"}


def load_manifest(manifest_path: Path) -> list[dict[str, Any]]:
    """Load and validate the repository manifest JSON."""
    if not manifest_path.exists():
        raise StateError(f"Manifest not found: {manifest_path}")
    try:
        raw = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise StateError(f"Failed to parse manifest {manifest_path}: {exc}") from exc
    if not isinstance(raw, dict) or not isinstance(raw.get("repos"), list):
        raise StateError(f"Manifest {manifest_path} must be a JSON object with a 'repos' list.")

    entries: list[dict[str, Any]] = []
    seen_slugs: set[str] = set()
    for idx, item in enumerate(raw["repos"]):
        if not isinstance(item, dict):
            raise StateError(f"Manifest entry #{idx} must be a JSON object.")
        slug = validate_repo_slug(item.get("slug", ""))
        if slug in seen_slugs:
            raise StateError(f"Duplicate repository slug in manifest: {slug}")
        seen_slugs.add(slug)

        local_dir = item.get("local_dir")
        if not isinstance(local_dir, str) or not local_dir.strip():
            raise StateError(f"Invalid local_dir for {slug}: {local_dir!r}")

        priority = item.get("priority")
        if not isinstance(priority, int) or isinstance(priority, bool) or priority < 1:
            raise StateError(f"Invalid priority for {slug}: {priority!r} (must be int >= 1)")

        default_branch = str(item.get("default_branch", "main")).strip() or "main"
        ecosystem = str(item.get("ecosystem", "mixed")).strip().lower()
        if ecosystem not in VALID_ECOSYSTEMS:
            raise StateError(
                f"Invalid ecosystem for {slug}: {ecosystem!r} (expected one of {sorted(VALID_ECOSYSTEMS)})"
            )

        outside_policy = str(item.get("outside_prs_policy", "open")).strip().lower()
        if outside_policy not in VALID_OUTSIDE_POLICIES:
            raise StateError(
                f"Invalid outside_prs_policy for {slug}: {outside_policy!r} "
                f"(expected one of {sorted(VALID_OUTSIDE_POLICIES)})"
            )

        review_policy = str(item.get("review_policy", "open")).strip().lower()
        if review_policy not in VALID_REVIEW_POLICIES:
            raise StateError(
                f"Invalid review_policy for {slug}: {review_policy!r} "
                f"(expected one of {sorted(VALID_REVIEW_POLICIES)})"
            )

        raw_aliases = item.get("upstream_aliases", [])
        if not isinstance(raw_aliases, list):
            raise StateError(f"Invalid upstream_aliases for {slug}: must be a list of slugs.")
        upstream_aliases = [validate_repo_slug(str(a)) for a in raw_aliases]

        raw_req_labels = item.get("required_issue_labels", [])
        if not isinstance(raw_req_labels, list):
            raise StateError(f"Invalid required_issue_labels for {slug}: must be a list of strings.")
        required_issue_labels = [
            str(lbl).strip().lower() for lbl in raw_req_labels if str(lbl).strip()
        ]

        gpu_ci_note = str(
            item.get("gpu_ci_note", "GPU CI jobs not run locally (CPU-only host).")
        ).strip()
        policy_note = str(item.get("policy_note", "")).strip()

        entries.append(
            {
                "slug": slug,
                "upstream_aliases": upstream_aliases,
                "local_dir": local_dir,
                "priority": priority,
                "default_branch": default_branch,
                "ecosystem": ecosystem,
                "outside_prs_policy": outside_policy,
                "required_issue_labels": required_issue_labels,
                "dco_required": bool(item.get("dco_required", False)),
                "cla_required": bool(item.get("cla_required", False)),
                "review_policy": review_policy,
                "policy_note": policy_note,
                "gpu_ci_note": gpu_ci_note,
            }
        )

    entries.sort(key=lambda r: (r["priority"], r["slug"]))
    return entries


def inspect_local_repo(
    entry: dict[str, Any],
    repos_root: Path,
    pull: bool = False,
    runner: CommandRunner = run_cmd,
    user_lookup: Callable[[], str | None] | None = None,
) -> dict[str, Any]:
    """Inspect a single local repository clone without mutating dirty working trees."""
    repo_path = resolve_contained_path(repos_root, entry["local_dir"])
    record: dict[str, Any] = {
        **entry,
        "local_path": str(repo_path),
        "exists": repo_path.exists(),
        "status": "missing",
        "current_branch": None,
        "head_sha": None,
        "upstream_remote": None,
        "fork_remote": None,
        "fork_owner": None,
        "pulled": False,
        "notes": [],
    }
    if not repo_path.exists():
        return record
    if not (repo_path / ".git").exists():
        record["status"] = "not_a_git_repo"
        record["notes"].append("Directory exists but does not contain .git.")
        return record

    status_res = runner(["git", "status", "--porcelain"], repo_path, 30.0)
    if status_res.returncode != 0:
        record["status"] = "error"
        record["notes"].append(status_res.stderr.strip() or "git status failed")
        return record

    is_dirty = bool(status_res.stdout.strip())
    branch_res = runner(["git", "rev-parse", "--abbrev-ref", "HEAD"], repo_path, 15.0)
    head_res = runner(["git", "rev-parse", "HEAD"], repo_path, 15.0)

    current_branch = branch_res.stdout.strip() if branch_res.returncode == 0 else None
    head_sha = head_res.stdout.strip() if head_res.returncode == 0 else None

    remotes = detect_fork_remote(
        repo_path,
        entry["slug"],
        upstream_aliases=entry.get("upstream_aliases", ()),
        runner=runner,
        user_lookup=user_lookup,
    )
    record["upstream_remote"] = remotes["upstream_remote"]
    record["fork_remote"] = remotes["fork_remote"]
    record["fork_owner"] = remotes["fork_owner"]
    record["current_branch"] = current_branch
    record["head_sha"] = head_sha

    if is_dirty:
        record["status"] = "dirty"
        record["notes"].append("Working tree has uncommitted changes; fast-forward skipped.")
    elif current_branch == "HEAD":
        record["status"] = "detached"
        record["notes"].append("Detached HEAD; fast-forward skipped.")
    else:
        record["status"] = "clean"

    if pull and record["status"] == "clean" and current_branch == entry["default_branch"]:
        pull_res = runner(["git", "pull", "--ff-only"], repo_path, 60.0)
        if pull_res.returncode == 0:
            record["pulled"] = True
            new_head = runner(["git", "rev-parse", "HEAD"], repo_path, 15.0)
            if new_head.returncode == 0 and new_head.stdout.strip():
                record["head_sha"] = new_head.stdout.strip()
        else:
            record["notes"].append(
                f"git pull --ff-only failed: {pull_res.stderr.strip() or pull_res.stdout.strip()}"
            )
    elif pull and record["status"] == "clean":
        record["notes"].append(
            f"On {current_branch!r}, not {entry['default_branch']!r}; fast-forward skipped "
            "(scaffold fetches the upstream target branch itself)."
        )

    return record


def sync_repos(
    manifest_path: Path,
    repos_root: Path,
    state_dir: Path,
    pull: bool = False,
    runner: CommandRunner = run_cmd,
) -> dict[str, Any]:
    """Run Stage 1 and write <state_dir>/repos.json."""
    entries = load_manifest(manifest_path)
    ensure_state_dir(state_dir)
    # One login lookup shared by every clone, made only if some clone needs it.
    login_lock = threading.Lock()
    login: list[str | None] = []

    def user_lookup() -> str | None:
        with login_lock:
            if not login:
                login.append(detect_gh_user(runner=runner))
            return login[0]

    def inspect(entry: dict[str, Any]) -> dict[str, Any]:
        return inspect_local_repo(
            entry, repos_root=repos_root, pull=pull, runner=runner, user_lookup=user_lookup
        )

    with ThreadPoolExecutor(max_workers=MAX_PARALLEL) as pool:
        repos = list(pool.map(inspect, entries))
    toolchains = detect_toolchains()
    payload: dict[str, Any] = {
        "manifest_path": str(manifest_path.resolve()),
        "repos_root": str(repos_root.resolve()),
        "pull_enabled": bool(pull),
        "toolchains": toolchains,
        "repos": repos,
    }
    write_json_atomic(state_dir / "repos.json", payload, schema_type="repos")
    return payload


def build_parser(parser: argparse.ArgumentParser | None = None) -> argparse.ArgumentParser:
    p = parser or argparse.ArgumentParser(
        prog="01_sync_repos.py",
        description="Stage 1: Inspect local repository clones and CPU toolchains.",
    )
    p.add_argument(
        "--manifest",
        type=Path,
        default=Path("repos.example.json"),
        help="Path to repos manifest JSON (default: repos.example.json).",
    )
    p.add_argument(
        "--repos-root",
        type=Path,
        default=Path.cwd(),
        help="Base directory containing local repo clones (default: current directory).",
    )
    p.add_argument(
        "--state-dir",
        type=Path,
        default=Path(DEFAULT_STATE_DIR),
        help=f"Pipeline state directory (default: {DEFAULT_STATE_DIR}).",
    )
    p.add_argument(
        "--pull",
        action="store_true",
        help="Fast-forward clean clones currently on their default branch (git pull --ff-only).",
    )
    return p


def main(argv: Sequence[str] | None = None) -> int:
    use_utf8_output()
    args = build_parser().parse_args(argv)
    try:
        payload = sync_repos(
            manifest_path=args.manifest,
            repos_root=args.repos_root,
            state_dir=args.state_dir,
            pull=args.pull,
        )
    except (PipelineError, ValueError, OSError) as exc:
        print(f"[stage 1: sync] ERROR: {exc}", file=sys.stderr)
        return 1
    present = sum(1 for r in payload["repos"] if r["exists"])
    clean = sum(1 for r in payload["repos"] if r["status"] == "clean")
    print(
        f"[stage 1: sync] {len(payload['repos'])} repos in manifest "
        f"({present} present, {clean} clean) -> {args.state_dir / 'repos.json'}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
