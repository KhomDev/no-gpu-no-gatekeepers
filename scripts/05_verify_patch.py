"""Stage 5: Verify the patch inside the isolated worktree.

Enforces minimal-diff guardrails, scans the diff for secrets and local user home
paths, executes targeted CPU verification commands (shell=False), and records
verbatim logs and GPU-CI caveats.

Writes: <state_dir>/verification.json (schema_type="verification")
"""

from __future__ import annotations

import argparse
import platform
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
    CommandRunner,
    StateError,
    ensure_state_dir,
    read_json_state,
    run_cmd,
    scan_text_for_leaks,
    split_command,
    write_json_atomic,
)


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


def _extract_untracked_files(porcelain_output: str) -> list[str]:
    untracked: list[str] = []
    for line in porcelain_output.splitlines():
        if line.startswith("?? "):
            untracked.append(line[3:].strip())
    return untracked


def verify_patch(
    state_dir: Path,
    commands: Sequence[str] = (),
    max_files: int = 5,
    max_lines: int = 250,
    allow_untracked: bool = False,
    allow_binary: bool = False,
    allow_empty_diff: bool = False,
    cmd_timeout: float = 120.0,
    runner: CommandRunner = run_cmd,
) -> dict[str, Any]:
    """Run Stage 5 and write <state_dir>/verification.json."""
    session = read_json_state(
        state_dir / "session.json",
        expected_schema_type="session",
        required_keys=("repo", "worktree_path", "branch", "base_sha", "issue"),
    )
    worktree_path = Path(session["worktree_path"]).resolve()
    if not worktree_path.is_dir():
        raise StateError(f"Worktree directory does not exist: {worktree_path}")

    base_sha = str(session["base_sha"])
    failures: list[str] = []

    status_res = runner(["git", "status", "--porcelain"], worktree_path, 30.0)
    if status_res.returncode != 0:
        raise StateError(f"git status failed in worktree: {status_res.stderr.strip()}")
    untracked = _extract_untracked_files(status_res.stdout)
    if untracked and not allow_untracked:
        failures.append(f"Untracked files present in worktree: {', '.join(untracked)}")

    numstat_res = runner(["git", "diff", "--numstat", base_sha], worktree_path, 30.0)
    if numstat_res.returncode != 0:
        raise StateError(f"git diff --numstat failed: {numstat_res.stderr.strip()}")
    diff_stats = parse_numstat(numstat_res.stdout)

    if diff_stats["file_count"] == 0 and not allow_empty_diff:
        failures.append("Diff against base_sha is empty (no tracked changes found).")
    if diff_stats["file_count"] > max_files:
        failures.append(
            f"Diff touches {diff_stats['file_count']} files (max allowed: {max_files})."
        )
    if diff_stats["total_changed_lines"] > max_lines:
        failures.append(
            f"Diff changes {diff_stats['total_changed_lines']} lines (max allowed: {max_lines})."
        )
    if diff_stats["binary_files"] and not allow_binary:
        failures.append(f"Binary files detected in diff: {', '.join(diff_stats['binary_files'])}")

    diff_res = runner(["git", "diff", base_sha], worktree_path, 30.0)
    if diff_res.returncode != 0:
        raise StateError(f"git diff failed: {diff_res.stderr.strip()}")
    leaks = scan_text_for_leaks(diff_res.stdout)
    if leaks:
        kinds = sorted({f.kind for f in leaks})
        failures.append(
            f"Secret or local-path leak detected in diff ({len(leaks)} finding(s): {', '.join(kinds)})."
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

    head_res = runner(["git", "rev-parse", "HEAD"], worktree_path, 15.0)
    head_sha = head_res.stdout.strip() if head_res.returncode == 0 else base_sha

    passed = len(failures) == 0
    ensure_state_dir(state_dir)
    payload: dict[str, Any] = {
        "passed": passed,
        "failures": failures,
        "repo": session["repo"],
        "branch": session["branch"],
        "base_sha": base_sha,
        "head_sha": head_sha,
        "untracked_files": untracked,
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
        description="Stage 5: Enforce diff guardrails, scan leaks, and run CPU tests.",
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
        help="CPU verification command to run with shell=False (repeatable).",
    )
    p.add_argument("--max-files", type=int, default=5, help="Max changed files (default: 5).")
    p.add_argument(
        "--max-lines", type=int, default=250, help="Max added+deleted lines (default: 250)."
    )
    p.add_argument("--allow-untracked", action="store_true", help="Allow untracked files.")
    p.add_argument("--allow-binary", action="store_true", help="Allow binary files in diff.")
    p.add_argument("--allow-empty-diff", action="store_true", help="Allow empty diff.")
    p.add_argument(
        "--timeout", type=float, default=120.0, help="Per-command timeout in seconds (default: 120)."
    )
    return p


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        payload = verify_patch(
            state_dir=args.state_dir,
            commands=args.commands,
            max_files=args.max_files,
            max_lines=args.max_lines,
            allow_untracked=args.allow_untracked,
            allow_binary=args.allow_binary,
            allow_empty_diff=args.allow_empty_diff,
            cmd_timeout=args.timeout,
        )
    except StateError as exc:
        print(f"[stage 5: verify] ERROR: {exc}", file=sys.stderr)
        return 1

    status = "PASSED" if payload["passed"] else "FAILED"
    print(
        f"[stage 5: verify] {status} "
        f"(files={payload['diff_stats']['file_count']}, "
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
