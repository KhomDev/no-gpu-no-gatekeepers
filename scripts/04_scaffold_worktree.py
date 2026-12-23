"""Stage 4: Create a sanitized branch and isolated git worktree off the repository's
target branch (preferring the fetched upstream tracking ref, never falling back to HEAD),
never dirtying the source repository working tree.

Refuses any preflight verdict other than GO (blocks SKIP, COMMENT_FIRST, and
UNVERIFIED) unless --force is explicitly passed.

Writes: <state_dir>/session.json (schema_type="session")
"""

from __future__ import annotations

import argparse
import sys
import tempfile
from collections.abc import Sequence
from pathlib import Path
from typing import Any

_SCRIPTS_DIR = Path(__file__).resolve().parent
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

from _common import (
    DEFAULT_STATE_DIR,
    CommandRunner,
    PathTraversalError,
    PipelineError,
    PolicyGateError,
    StateError,
    detect_fork_remote,
    ensure_state_dir,
    read_json_state,
    resolve_contained_path,
    run_cmd,
    sanitize_branch_name,
    sanitize_slug,
    use_utf8_output,
    validate_repo_slug,
    write_json_atomic,
)

ECOSYSTEM_COMMANDS: dict[str, list[str]] = {
    "python": ["python -m pytest tests/<target_test>.py", "ruff check <changed_files>"],
    "cpp": [
        "cmake -B build -DGGML_CUDA=OFF -DGGML_METAL=OFF -DGGML_VULKAN=OFF -DLLAMA_BUILD_TESTS=ON",
        "ctest --test-dir build -R <target_test> --output-on-failure",
    ],
    "go": ["go test -v ./<pkg> -run <TestName>"],
    "node": ["node --test <target_test>"],
    "rust": ["cargo test -p <crate> <test_name>", "cargo fmt --check"],
    "mixed": ["python -m pytest <target_test>", "ruff check <changed_files>"],
}


FETCH_TIMEOUT_SEC = 300.0


def _is_within(child: Path, parent: Path) -> bool:
    try:
        child.resolve().relative_to(parent.resolve())
        return True
    except ValueError:
        return False


def _resolve_base_ref(
    repo_path: Path,
    target_branch: str,
    upstream_remote: str | None,
    fork_remote: str | None,
    explicit_base_ref: str | None,
    fetch: bool,
    runner: CommandRunner,
) -> str:
    """Resolve the git base ref safely, fetching it from upstream first.

    Never falls back silently to HEAD, to a stale tracking ref, or to the user's fork.
    """
    if explicit_base_ref:
        verify = runner(["git", "rev-parse", "--verify", explicit_base_ref], repo_path, 15.0)
        if verify.returncode != 0:
            raise StateError(
                f"Explicit --base-ref {explicit_base_ref!r} does not exist in {repo_path}."
            )
        return explicit_base_ref

    # Candidate remote names in priority order: detected upstream_remote, upstream, origin
    remote_candidates: list[str] = []
    for candidate in (upstream_remote, "upstream", "origin"):
        if candidate and candidate != fork_remote and candidate not in remote_candidates:
            remote_candidates.append(candidate)

    if fetch:
        listed = runner(["git", "remote"], repo_path, 15.0)
        existing = listed.stdout.split() if listed.returncode == 0 else []
        remote = next((r for r in remote_candidates if r in existing), None)
        if remote is None:
            raise StateError(
                f"No upstream remote found in {repo_path}; add one with "
                "'git remote add upstream <url>', or pass --no-fetch to use local refs."
            )
        res = runner(
            [
                "git",
                "fetch",
                "--no-tags",
                remote,
                f"+refs/heads/{target_branch}:refs/remotes/{remote}/{target_branch}",
            ],
            repo_path,
            FETCH_TIMEOUT_SEC,
        )
        if res.returncode != 0:
            raise StateError(
                f"Could not fetch {target_branch!r} from {remote!r} in {repo_path}: "
                f"{res.stderr.strip() or res.stdout.strip()}. "
                "Pass --no-fetch to build on the last fetched copy instead."
            )
        return f"{remote}/{target_branch}"

    for remote in remote_candidates:
        remote_ref = f"refs/remotes/{remote}/{target_branch}"
        check = runner(["git", "rev-parse", "--verify", remote_ref], repo_path, 15.0)
        if check.returncode == 0:
            return f"{remote}/{target_branch}"

    local_ref = f"refs/heads/{target_branch}"
    check_local = runner(["git", "rev-parse", "--verify", local_ref], repo_path, 15.0)
    if check_local.returncode == 0:
        return target_branch

    fetch_remote = upstream_remote or "origin"
    raise StateError(
        f"Target branch {target_branch!r} not found locally or on remote {fetch_remote!r} "
        f"in {repo_path}. Refusing to fall back to HEAD; run "
        f"'git -C {repo_path} fetch {fetch_remote} {target_branch}' first."
    )


def _load_selected_preflight(
    state_dir: Path,
    candidate: int | None = None,
    preflight_path: Path | None = None,
) -> dict[str, Any]:
    if preflight_path is not None:
        return read_json_state(
            preflight_path,
            expected_schema_type="preflight",
            required_keys=("verdict", "repo", "issue"),
        )
    if candidate is not None:
        if candidate < 1:
            raise StateError(f"--candidate must be >= 1, got {candidate}.")
        summary = read_json_state(
            state_dir / "scout_summary.json",
            expected_schema_type="scout_summary",
            required_keys=("preflight_results",),
        )
        results = summary["preflight_results"]
        if not isinstance(results, list) or candidate > len(results):
            raise StateError(
                f"--candidate {candidate} is out of range "
                f"(scout_summary.json has {len(results) if isinstance(results, list) else 0} candidate(s))."
            )
        chosen = results[candidate - 1]
        pf_file = chosen.get("preflight_file")
        if not isinstance(pf_file, str) or not pf_file.strip():
            raise StateError(f"Candidate #{candidate} in scout_summary.json has no preflight_file.")
        return read_json_state(
            resolve_contained_path(state_dir, pf_file),
            expected_schema_type="preflight",
            required_keys=("verdict", "repo", "issue"),
        )
    return read_json_state(
        state_dir / "preflight.json",
        expected_schema_type="preflight",
        required_keys=("verdict", "repo", "issue"),
    )


def scaffold_worktree(
    state_dir: Path,
    worktree_root: Path | None = None,
    prefix: str = "fix",
    base_ref: str | None = None,
    fork_remote: str | None = None,
    fork_owner: str | None = None,
    candidate: int | None = None,
    preflight_path: Path | None = None,
    fetch: bool = True,
    force: bool = False,
    runner: CommandRunner = run_cmd,
) -> dict[str, Any]:
    """Run Stage 4 and write <state_dir>/session.json."""
    preflight = _load_selected_preflight(
        state_dir=state_dir,
        candidate=candidate,
        preflight_path=preflight_path,
    )
    repos_state = read_json_state(
        state_dir / "repos.json",
        expected_schema_type="repos",
        required_keys=("repos",),
    )

    verdict = preflight["verdict"]
    if verdict != "GO" and not force:
        raise PolicyGateError(
            f"Preflight verdict is {verdict!r}; refusing to scaffold worktree without --force."
        )

    repo_slug = validate_repo_slug(preflight["repo"])
    issue = preflight["issue"]
    issue_number = int(issue["number"])
    issue_title = str(issue.get("title") or f"issue-{issue_number}")

    repo_entry = next((r for r in repos_state["repos"] if r["slug"] == repo_slug), None)
    if repo_entry is None or not repo_entry.get("local_path"):
        raise StateError(f"Repository {repo_slug} not found in repos.json.")

    repo_path = Path(repo_entry["local_path"]).resolve()
    if not repo_path.is_dir() or not (repo_path / ".git").exists():
        raise StateError(f"Local git clone does not exist at {repo_path}.")

    branch = sanitize_branch_name(issue_number, issue_title, prefix=prefix)
    root = (
        worktree_root.resolve()
        if worktree_root is not None
        else (Path(tempfile.gettempdir()) / "ngng-worktrees").resolve()
    )
    root.mkdir(parents=True, exist_ok=True)

    wt_folder_name = sanitize_slug(f"{repo_slug.replace('/', '-')}-{issue_number}", max_len=56)
    worktree_path = resolve_contained_path(root, wt_folder_name)

    if _is_within(worktree_path, repo_path) or _is_within(repo_path, worktree_path):
        raise PathTraversalError(
            f"Worktree path {worktree_path} must be strictly outside repository {repo_path}."
        )
    if worktree_path.exists():
        raise StateError(f"Target worktree path already exists: {worktree_path}")

    upstream_aliases = list(repo_entry.get("upstream_aliases") or [])
    remotes = detect_fork_remote(
        repo_path,
        repo_slug,
        upstream_aliases=upstream_aliases,
        expected_fork_owner=fork_owner,
        runner=runner,
    )

    policy = dict(preflight.get("policy") or {})
    if repo_entry.get("dco_required"):
        policy["dco_required"] = True
    if repo_entry.get("cla_required"):
        policy["cla_required"] = True

    target_branch = str(
        policy.get("target_branch") or repo_entry.get("default_branch") or "main"
    )
    ref = _resolve_base_ref(
        repo_path=repo_path,
        target_branch=target_branch,
        upstream_remote=remotes["upstream_remote"],
        fork_remote=remotes["fork_remote"],
        explicit_base_ref=base_ref,
        fetch=fetch,
        runner=runner,
    )

    add_res = runner(
        ["git", "worktree", "add", "-b", branch, str(worktree_path), ref],
        repo_path,
        60.0,
    )
    if add_res.returncode != 0:
        raise StateError(
            f"git worktree add failed (exit {add_res.returncode}): "
            f"{add_res.stderr.strip() or add_res.stdout.strip()}"
        )

    sha_res = runner(["git", "rev-parse", "HEAD"], worktree_path, 15.0)
    if sha_res.returncode != 0 or not sha_res.stdout.strip():
        raise StateError("Failed to determine base HEAD SHA inside new worktree.")
    base_sha = sha_res.stdout.strip()

    resolved_fork_remote = fork_remote or remotes["fork_remote"]
    resolved_fork_owner = fork_owner or remotes["fork_owner"]

    ecosystem = str(repo_entry.get("ecosystem") or "mixed")
    ensure_state_dir(state_dir)
    payload: dict[str, Any] = {
        "repo": repo_slug,
        "upstream_aliases": upstream_aliases,
        "repo_path": str(repo_path),
        "worktree_path": str(worktree_path),
        "branch": branch,
        "target_branch": target_branch,
        "base_ref": ref,
        "base_sha": base_sha,
        "upstream_remote": remotes["upstream_remote"],
        "fork_remote": resolved_fork_remote,
        "fork_owner": resolved_fork_owner,
        "ecosystem": ecosystem,
        "policy": policy,
        "gpu_ci_note": str(
            repo_entry.get("gpu_ci_note") or "GPU CI jobs not run locally (CPU-only host)."
        ),
        "issue": {
            "number": issue_number,
            "title": issue_title,
            "url": str(issue.get("url") or f"https://github.com/{repo_slug}/issues/{issue_number}"),
        },
        "suggested_commands": list(ECOSYSTEM_COMMANDS.get(ecosystem, ECOSYSTEM_COMMANDS["mixed"])),
    }
    write_json_atomic(state_dir / "session.json", payload, schema_type="session")
    return payload


def build_parser(parser: argparse.ArgumentParser | None = None) -> argparse.ArgumentParser:
    p = parser or argparse.ArgumentParser(
        prog="04_scaffold_worktree.py",
        description="Stage 4: Create a sanitized branch and isolated git worktree.",
    )
    p.add_argument(
        "--state-dir",
        type=Path,
        default=Path(DEFAULT_STATE_DIR),
        help=f"Pipeline state directory (default: {DEFAULT_STATE_DIR}).",
    )
    p.add_argument(
        "--worktree-root",
        type=Path,
        default=None,
        help="External parent directory for isolated git worktrees (default: OS temp dir).",
    )
    p.add_argument("--prefix", default="fix", help="Branch prefix (default: fix).")
    p.add_argument(
        "--base-ref",
        default=None,
        help="Optional git base ref (defaults to fetched upstream/<target_branch> or local target_branch).",
    )
    p.add_argument(
        "--candidate",
        type=int,
        default=None,
        help="1-based candidate index from scout_summary.json (e.g. --candidate 2).",
    )
    p.add_argument(
        "--preflight",
        type=Path,
        default=None,
        help="Explicit preflight JSON file path (overrides default preflight.json).",
    )
    p.add_argument(
        "--no-fetch",
        action="store_false",
        dest="fetch",
        help="Do not fetch first; build on the last fetched upstream branch (may be outdated).",
    )
    p.add_argument("--fork-remote", default=None, help="Optional fork git remote name override.")
    p.add_argument("--fork-owner", default=None, help="Optional fork GitHub owner login override.")
    p.add_argument(
        "--force",
        action="store_true",
        help="Proceed even if preflight verdict is not GO (e.g., UNVERIFIED or COMMENT_FIRST).",
    )
    return p


def main(argv: Sequence[str] | None = None) -> int:
    use_utf8_output()
    args = build_parser().parse_args(argv)
    try:
        payload = scaffold_worktree(
            state_dir=args.state_dir,
            worktree_root=args.worktree_root,
            prefix=args.prefix,
            base_ref=args.base_ref,
            fork_remote=args.fork_remote,
            fork_owner=args.fork_owner,
            candidate=args.candidate,
            preflight_path=args.preflight,
            fetch=args.fetch,
            force=args.force,
        )
    except (PipelineError, ValueError, OSError) as exc:
        print(f"[stage 4: scaffold] ERROR: {exc}", file=sys.stderr)
        return 1
    print(
        f"[stage 4: scaffold] Created worktree {payload['worktree_path']} "
        f"(branch={payload['branch']}, base={payload['base_ref']}@{payload['base_sha'][:10]}) "
        f"-> {args.state_dir / 'session.json'}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
