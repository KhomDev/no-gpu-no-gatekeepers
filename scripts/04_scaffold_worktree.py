"""Stage 4: Create a sanitized branch and isolated git worktree off the repository's
target branch, never dirtying the source repository working tree.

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
    PolicyGateError,
    StateError,
    detect_fork_remote,
    ensure_state_dir,
    read_json_state,
    resolve_contained_path,
    run_cmd,
    sanitize_branch_name,
    sanitize_slug,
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
    "mixed": ["python -m pytest <target_test>", "ruff check <changed_files>"],
}


def _is_within(child: Path, parent: Path) -> bool:
    try:
        child.resolve().relative_to(parent.resolve())
        return True
    except ValueError:
        return False


def scaffold_worktree(
    state_dir: Path,
    worktree_root: Path | None = None,
    prefix: str = "fix",
    base_ref: str | None = None,
    fork_remote: str | None = None,
    fork_owner: str | None = None,
    force: bool = False,
    runner: CommandRunner = run_cmd,
) -> dict[str, Any]:
    """Run Stage 4 and write <state_dir>/session.json."""
    preflight = read_json_state(
        state_dir / "preflight.json",
        expected_schema_type="preflight",
        required_keys=("verdict", "repo", "issue"),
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

    policy = preflight.get("policy") or {}
    target_branch = str(
        policy.get("target_branch") or repo_entry.get("default_branch") or "main"
    )
    ref = base_ref or target_branch
    verify_ref = runner(["git", "rev-parse", "--verify", ref], repo_path, 15.0)
    if verify_ref.returncode != 0:
        ref = "HEAD"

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

    remotes = detect_fork_remote(repo_path, repo_slug, runner=runner)
    resolved_fork_remote = fork_remote or remotes["fork_remote"]
    resolved_fork_owner = fork_owner or remotes["fork_owner"]

    ecosystem = str(repo_entry.get("ecosystem") or "mixed")
    ensure_state_dir(state_dir)
    payload: dict[str, Any] = {
        "repo": repo_slug,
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
        help="Optional git base ref (defaults to target_branch or HEAD).",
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
    args = build_parser().parse_args(argv)
    try:
        payload = scaffold_worktree(
            state_dir=args.state_dir,
            worktree_root=args.worktree_root,
            prefix=args.prefix,
            base_ref=args.base_ref,
            fork_remote=args.fork_remote,
            fork_owner=args.fork_owner,
            force=args.force,
        )
    except (PolicyGateError, PathTraversalError, StateError) as exc:
        print(f"[stage 4: scaffold] BLOCKED: {exc}", file=sys.stderr)
        return 1
    print(
        f"[stage 4: scaffold] branch={payload['branch']} "
        f"worktree={payload['worktree_path']} -> {args.state_dir / 'session.json'}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
