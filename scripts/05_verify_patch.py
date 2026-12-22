"""Stage 5: Verify the committed patch inside the isolated worktree.

Enforces:
- At least one --cmd CPU verification command is executed and passes
- Clean working tree (no uncommitted or untracked files) and HEAD != base_sha
- Lane-aware minimal-diff guardrails (--lane 1: 5 files / 250 lines; --lane 2: 2 files / 50 lines)
- DCO Signed-off-by commit check using session policy snapshot + live repo policy
  (immune to preflight.json being overwritten by another repo)
- Secret and local-path leakage scan over ONLY added lines in git diff <base_sha>..HEAD
- Verbatim capture of BOTH stdout and stderr

Writes: <state_dir>/verification.json (schema_type="verification")
"""

from __future__ import annotations

import argparse
import importlib
import platform
import re
import sys
import time
from collections.abc import Sequence
from pathlib import Path
from typing import Any

_SCRIPTS_DIR = Path(__file__).resolve().parent
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

from _common import (
    DEFAULT_STATE_DIR,
    GIT_PLAIN_DIFF,
    CommandRunner,
    PipelineError,
    StateError,
    ensure_state_dir,
    read_json_state,
    run_cmd,
    scan_diff_for_leaks,
    split_command,
    use_utf8_output,
    write_json_atomic,
)

stage03 = importlib.import_module("03_preflight_policy")

LANE_DEFAULTS: dict[int, tuple[int, int]] = {
    1: (5, 250),  # Issue Lane: max 5 files, 250 lines
    2: (2, 50),   # Discovery Lane: max 2 files, 50 lines
}
SIGNED_OFF_RE = re.compile(r"(?im)^signed-off-by:[ \t]+[^\s<][^\n<]*?[ \t]<[^>\s]+@[^>\s]+>\s*$")


def parse_numstat(numstat_output: str) -> dict[str, Any]:
    """Parse git diff --numstat into file count, line churn, and binary flags."""
    files: list[dict[str, Any]] = []
    added_total = 0
    deleted_total = 0
    binary_files: list[str] = []

    for line in numstat_output.splitlines():
        if not line.strip():
            continue
        parts = line.split("\t", 2)
        if len(parts) != 3:
            continue
        add_s, del_s, path = parts
        if add_s == "-" or del_s == "-":
            binary_files.append(path)
            files.append({"path": path, "added": 0, "deleted": 0, "binary": True})
        else:
            added = int(add_s)
            deleted = int(del_s)
            added_total += added
            deleted_total += deleted
            files.append({"path": path, "added": added, "deleted": deleted, "binary": False})

    return {
        "file_count": len(files),
        "added_lines": added_total,
        "deleted_lines": deleted_total,
        "total_changed_lines": added_total + deleted_total,
        "binary_files": binary_files,
        "files": files,
    }


def check_dco_signoffs(
    worktree_path: Path,
    base_sha: str,
    runner: CommandRunner = run_cmd,
) -> list[str]:
    """Return commit SHAs in base_sha..HEAD missing a Signed-off-by trailer."""
    res = runner(
        ["git", "log", "--format=%H%x1f%B%x1e", f"{base_sha}..HEAD"],
        worktree_path,
        30.0,
    )
    if res.returncode != 0:
        return ["<git-log-failed>"]
    missing: list[str] = []
    for raw_entry in res.stdout.split("\x1e"):
        entry = raw_entry.strip()
        if not entry or "\x1f" not in entry:
            continue
        sha, body = entry.split("\x1f", 1)
        if not SIGNED_OFF_RE.search(body):
            missing.append(sha.strip()[:12])
    return missing


def resolve_dco_required(
    session: dict[str, Any],
    state_dir: Path,
    require_dco: bool | None = None,
) -> bool:
    """Determine DCO requirement without allowing cross-repo preflight.json to weaken it."""
    if require_dco is not None:
        return bool(require_dco)

    dco_required = bool((session.get("policy") or {}).get("dco_required", False))

    # Live re-check on the session's own repo_path (strictest wins)
    repo_path_str = session.get("repo_path")
    if repo_path_str:
        repo_path = Path(str(repo_path_str))
        if repo_path.is_dir():
            _, contrib_txt, _, tpl_txt, agents_txt = stage03._read_local_policy_files(repo_path)
            live_signals = stage03.detect_policy_signals(
                contrib_txt, tpl_txt, agents_text=agents_txt
            )
            if live_signals.get("dco_required"):
                dco_required = True

    # Only consult preflight.json if it matches THIS session's (repo, issue)
    preflight_path = state_dir / "preflight.json"
    if preflight_path.exists():
        try:
            pf = read_json_state(preflight_path, expected_schema_type="preflight")
            if (
                pf.get("repo") == session.get("repo")
                and (pf.get("issue") or {}).get("number") == (session.get("issue") or {}).get("number")
                and (pf.get("policy") or {}).get("dco_required")
            ):
                dco_required = True
        except StateError:
            pass

    return dco_required


def verify_patch(
    state_dir: Path,
    commands: Sequence[str] = (),
    lane: int = 1,
    max_files: int | None = None,
    max_lines: int | None = None,
    allow_binary: bool = False,
    require_dco: bool | None = None,
    cmd_timeout: float = 120.0,
    runner: CommandRunner = run_cmd,
) -> dict[str, Any]:
    """Run Stage 5 and write <state_dir>/verification.json."""
    if lane not in LANE_DEFAULTS:
        raise ValueError(f"Unsupported lane: {lane!r} (expected 1 or 2).")
    default_files, default_lines = LANE_DEFAULTS[lane]
    eff_max_files = default_files if max_files is None else max_files
    eff_max_lines = default_lines if max_lines is None else max_lines

    session = read_json_state(
        state_dir / "session.json",
        expected_schema_type="session",
        required_keys=("repo", "worktree_path", "branch", "base_sha", "issue"),
    )
    worktree_path = Path(session["worktree_path"]).resolve()
    if not worktree_path.is_dir():
        raise StateError(f"Worktree directory does not exist: {worktree_path}")

    dco_required = resolve_dco_required(session, state_dir, require_dco=require_dco)

    base_sha = str(session["base_sha"])
    failures: list[str] = []

    if not commands:
        failures.append(
            "At least one --cmd CPU verification command is required (cannot verify with 0 commands)."
        )

    status_res = runner(["git", "status", "--porcelain"], worktree_path, 30.0)
    if status_res.returncode != 0:
        raise StateError(f"git status failed in worktree: {status_res.stderr.strip()}")
    dirty_lines = [line for line in status_res.stdout.splitlines() if line.strip()]
    if dirty_lines:
        failures.append(
            f"Working tree is not clean ({len(dirty_lines)} uncommitted/untracked entry(ies)); "
            "commit all intended changes before running verify."
        )

    head_res = runner(["git", "rev-parse", "HEAD"], worktree_path, 15.0)
    if head_res.returncode != 0 or not head_res.stdout.strip():
        raise StateError("Failed to read HEAD SHA in worktree.")
    head_sha = head_res.stdout.strip()

    if head_sha == base_sha:
        failures.append(
            "No commits found ahead of base_sha (HEAD == base_sha); commit your fix before verifying."
        )

    diff_range = f"{base_sha}..HEAD"
    numstat_res = runner(["git", "diff", "--numstat", diff_range], worktree_path, 30.0)
    if numstat_res.returncode != 0:
        raise StateError(f"git diff --numstat failed: {numstat_res.stderr.strip()}")
    diff_stats = parse_numstat(numstat_res.stdout)

    if diff_stats["file_count"] == 0:
        failures.append("Committed diff against base_sha is empty.")
    if diff_stats["file_count"] > eff_max_files:
        failures.append(
            f"Diff touches {diff_stats['file_count']} files "
            f"(lane {lane} max allowed: {eff_max_files})."
        )
    if diff_stats["total_changed_lines"] > eff_max_lines:
        failures.append(
            f"Diff changes {diff_stats['total_changed_lines']} lines "
            f"(lane {lane} max allowed: {eff_max_lines})."
        )
    if diff_stats["binary_files"] and not allow_binary:
        failures.append(f"Binary files detected in diff: {', '.join(diff_stats['binary_files'])}")

    diff_res = runner([*GIT_PLAIN_DIFF, diff_range], worktree_path, 30.0)
    if diff_res.returncode != 0:
        raise StateError(f"git diff failed: {diff_res.stderr.strip()}")
    leaks = scan_diff_for_leaks(diff_res.stdout)
    if leaks:
        kinds = sorted({f.kind for f in leaks})
        failures.append(
            f"Secret or local-path leak detected in added diff lines ({len(leaks)} finding(s): {', '.join(kinds)})."
        )

    dco_missing_commits: list[str] = []
    if dco_required and head_sha != base_sha:
        dco_missing_commits = check_dco_signoffs(worktree_path, base_sha, runner=runner)
        if dco_missing_commits:
            failures.append(
                "Repository requires DCO sign-off (git commit -s / Signed-off-by:) "
                f"but commit(s) lack sign-off: {', '.join(dco_missing_commits)}"
            )

    command_records: list[dict[str, Any]] = []
    for raw_cmd in commands:
        argv = split_command(raw_cmd)
        started = time.monotonic()
        res = runner(argv, worktree_path, cmd_timeout)
        elapsed = round(time.monotonic() - started, 3)
        rec = {
            "raw": raw_cmd,
            "argv": res.argv,
            "returncode": res.returncode,
            "stdout": res.stdout,
            "stderr": res.stderr,
            "timed_out": res.timed_out,
            "duration_sec": elapsed,
        }
        command_records.append(rec)
        if res.returncode != 0 or res.timed_out:
            failures.append(
                f"Verification command failed (exit {res.returncode}): {raw_cmd}"
            )

    passed = len(failures) == 0
    ensure_state_dir(state_dir)
    payload: dict[str, Any] = {
        "passed": passed,
        "failures": failures,
        "lane": lane,
        "guardrails": {"max_files": eff_max_files, "max_lines": eff_max_lines},
        "repo": session["repo"],
        "issue_number": int(session["issue"]["number"]),
        "worktree_path": str(worktree_path),
        "branch": session["branch"],
        "base_sha": base_sha,
        "head_sha": head_sha,
        "dco_required": dco_required,
        "dco_missing_commits": dco_missing_commits,
        "dirty_entries": dirty_lines,
        "diff_stats": diff_stats,
        "leak_findings": [f.to_dict() for f in leaks],
        "commands": command_records,
        "environment": {
            "os": f"{platform.system()} {platform.release()}",
            "python_version": platform.python_version(),
        },
        "gpu_ci_not_run_locally": str(
            session.get("gpu_ci_note") or "GPU CI jobs not run locally (CPU-only host)."
        ),
    }
    write_json_atomic(state_dir / "verification.json", payload, schema_type="verification")
    return payload


def build_parser(parser: argparse.ArgumentParser | None = None) -> argparse.ArgumentParser:
    p = parser or argparse.ArgumentParser(
        prog="05_verify_patch.py",
        description="Stage 5: Enforce committed diff guardrails, DCO, leak scan, and CPU tests.",
    )
    p.add_argument(
        "--state-dir",
        type=Path,
        default=Path(DEFAULT_STATE_DIR),
        help=f"Pipeline state directory (default: {DEFAULT_STATE_DIR}).",
    )
    p.add_argument(
        "--cmd",
        action="append",
        default=[],
        dest="commands",
        help="CPU verification command to run with shell=False (repeatable; at least 1 required).",
    )
    p.add_argument(
        "--lane",
        type=int,
        choices=(1, 2),
        default=1,
        help="Workflow lane guardrails: 1=Issue Lane (5 files/250 lines), 2=Discovery Lane (2 files/50 lines).",
    )
    p.add_argument("--max-files", type=int, default=None, help="Override lane max changed files.")
    p.add_argument(
        "--max-lines", type=int, default=None, help="Override lane max added+deleted lines."
    )
    p.add_argument("--allow-binary", action="store_true", help="Allow binary files in diff.")
    p.add_argument(
        "--require-dco",
        action="store_true",
        default=None,
        help="Force DCO Signed-off-by commit check (auto-enabled from session/repo policy when required).",
    )
    p.add_argument(
        "--timeout", type=float, default=120.0, help="Per-command timeout in seconds (default: 120)."
    )
    return p


def main(argv: Sequence[str] | None = None) -> int:
    use_utf8_output()
    args = build_parser().parse_args(argv)
    try:
        payload = verify_patch(
            state_dir=args.state_dir,
            commands=args.commands,
            lane=args.lane,
            max_files=args.max_files,
            max_lines=args.max_lines,
            allow_binary=args.allow_binary,
            require_dco=args.require_dco,
            cmd_timeout=args.timeout,
        )
    except (PipelineError, ValueError, OSError) as exc:
        print(f"[stage 5: verify] ERROR: {exc}", file=sys.stderr)
        return 1

    status = "PASSED" if payload["passed"] else "FAILED"
    print(
        f"[stage 5: verify] {status} "
        f"(lane={payload['lane']}, files={payload['diff_stats']['file_count']}, "
        f"lines={payload['diff_stats']['total_changed_lines']}, "
        f"cmds={len(payload['commands'])}) -> {args.state_dir / 'verification.json'}"
    )
    if not payload["passed"]:
        for item in payload["failures"]:
            print(f"  - {item}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
