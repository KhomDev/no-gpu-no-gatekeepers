"""Stage 6: Re-verify the committed worktree, render the PR body from verified
state artifacts, and print safe POSIX and PowerShell push/PR commands targeting
the user's fork remote (NEVER upstream origin or an unverified remote).

STRICT HUMAN-IN-THE-LOOP: This script NEVER runs git push, gh pr create,
or any remote GitHub mutation.

Writes: <state_dir>/pr_body.md
"""

from __future__ import annotations

import argparse
import importlib
import re
import sys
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
    PolicyGateError,
    detect_fork_remote,
    ensure_state_dir,
    is_upstream_remote,
    quote_posix,
    quote_powershell,
    quote_powershell_native,
    read_json_state,
    run_cmd,
    sanitize_title,
    scan_diff_for_leaks,
    scan_text_for_leaks,
    use_utf8_output,
    write_text_atomic,
)

stage05 = importlib.import_module("05_verify_patch")

TICK = "\x60"
FENCE = TICK * 3
MAX_LOG_CHARS = 6000
KNOWN_TOOL_NAMES = {
    "python",
    "python3",
    "python.exe",
    "pytest",
    "pytest.exe",
    "ruff",
    "ruff.exe",
    "git",
    "git.exe",
    "go",
    "go.exe",
    "node",
    "node.exe",
    "cmake",
    "cmake.exe",
    "ctest",
    "ctest.exe",
}
MANDATORY_SECTION_RE = re.compile(
    r"(?i)(?:do\s+not\s+delete|ai\s+usage\s+disclosure|contributor\s+license\s+agreement)"
)


def _display_command(argv: Sequence[str]) -> str:
    """Format an argv list for public PR logs without exposing local tool home paths."""
    if not argv:
        return ""
    parts = [str(a) for a in argv]
    exe_name = Path(parts[0]).name.lower()
    if exe_name in KNOWN_TOOL_NAMES and (":" in parts[0] or "/" in parts[0] or "\\" in parts[0]):
        parts[0] = Path(parts[0]).name
    return " ".join(parts)


def _trim_preserving_tail(text: str, limit: int = MAX_LOG_CHARS) -> str:
    """Keep full output up to limit; if longer, preserve both head and tail summary."""
    cleaned = text.strip()
    if len(cleaned) <= limit:
        return cleaned
    half = max(200, (limit - 64) // 2)
    omitted = len(cleaned) - (2 * half)
    return f"{cleaned[:half]}\n... (truncated {omitted} chars) ...\n{cleaned[-half:]}"


def _format_verification_block(verification: dict[str, Any]) -> str:
    env = verification.get("environment") or {}
    stats = verification.get("diff_stats") or {}
    lines: list[str] = [
        f"- **Environment:** {env.get('os', 'unknown')} | Python {env.get('python_version', 'unknown')}",
        (
            f"- **Diff stats:** {stats.get('file_count', 0)} file(s), "
            f"+{stats.get('added_lines', 0)} / -{stats.get('deleted_lines', 0)} lines"
        ),
        f"- **Commit SHA:** {verification.get('head_sha', 'unknown')}",
    ]
    commands = verification.get("commands") or []
    lines.append("")
    lines.append("Commands run locally (CPU-only):")
    for cmd in commands:
        disp = _display_command(cmd.get("argv") or [cmd.get("raw", "")])
        rc = cmd.get("returncode", -1)
        lines.append(
            f"- {TICK}{disp}{TICK} -> exit {TICK}{rc}{TICK} ({cmd.get('duration_sec', 0)}s)"
        )
        stdout_txt = (cmd.get("stdout") or "").strip()
        stderr_txt = (cmd.get("stderr") or "").strip()
        combined_parts: list[str] = []
        if stdout_txt:
            combined_parts.append(f"[stdout]\n{stdout_txt}" if stderr_txt else stdout_txt)
        if stderr_txt:
            combined_parts.append(f"[stderr]\n{stderr_txt}" if stdout_txt else stderr_txt)
        if combined_parts:
            trimmed = _trim_preserving_tail("\n\n".join(combined_parts))
            lines.append(f"{FENCE}text")
            lines.append(trimmed)
            lines.append(FENCE)

    lines.append("")
    lines.append(
        f"- **GPU / CI coverage not run locally:** "
        f"{verification.get('gpu_ci_not_run_locally', 'GPU CI jobs not run locally (CPU-only host).')}"
    )
    return "\n".join(lines)


def _render_human_agent_template(
    template_raw: str,
    agent_content: str,
) -> str:
    """Preserve HUMAN: section verbatim untouched and populate only AGENT: section."""
    agent_match = re.search(r"(?m)^(\s*(?:#+\s*)?AGENT\s*:).*$", template_raw)
    if not agent_match:
        return f"{template_raw.rstrip()}\n\nAGENT:\n{agent_content}\n"

    agent_line_end = agent_match.end()
    after_agent = template_raw[agent_line_end:]
    next_section = re.search(r"(?m)^\s*(?:#+\s*)?(?:HUMAN\s*:|##\s+)", after_agent)

    if next_section:
        tail = after_agent[next_section.start() :]
        return f"{template_raw[:agent_line_end]}\n\n{agent_content}\n\n{tail.lstrip()}"
    return f"{template_raw[:agent_line_end]}\n\n{agent_content}\n"


def _extract_mandatory_sections(template_raw: str) -> list[str]:
    """Extract markdown sections that must not be deleted (e.g. llama.cpp Requirements, CLA)."""
    if not template_raw.strip():
        return []
    blocks = re.split(r"(?m)(?=^#{1,3}\s+)", template_raw)
    preserved: list[str] = []
    for block in blocks:
        stripped = block.strip()
        if stripped and MANDATORY_SECTION_RE.search(stripped):
            preserved.append(stripped)
    return preserved


def render_pr_body(
    preflight: dict[str, Any],
    session: dict[str, Any],
    verification: dict[str, Any],
    summary: str | None = None,
) -> str:
    """Render PR body Markdown from verified state artifacts."""
    issue = session["issue"]
    issue_num = int(issue["number"])
    issue_title = str(issue.get("title") or f"Issue #{issue_num}")
    summary_text = (summary or f"Minimal CPU-verified fix for #{issue_num}: {issue_title}.").strip()
    verification_block = _format_verification_block(verification)

    policy = session.get("policy") or preflight.get("policy") or {}
    template_raw = str(policy.get("pr_template_raw") or "")
    has_human_agent = bool(policy.get("has_human_agent_markers"))

    if has_human_agent and template_raw.strip():
        agent_body = (
            f"{summary_text}\n\n"
            f"Fixes #{issue_num}\n\n"
            f"### Local Verification (CPU-Only)\n"
            f"{verification_block}"
        )
        return _render_human_agent_template(template_raw, agent_body)

    sections: list[str] = [
        "## Summary",
        "",
        summary_text,
        "",
        f"Fixes #{issue_num}",
        "",
        "## Local Verification (CPU-Only)",
        "",
        verification_block,
        "",
        "## Unverified GPU / CI Coverage",
        "",
        str(
            verification.get("gpu_ci_not_run_locally")
            or "GPU CI jobs not run locally (CPU-only host)."
        ),
    ]

    mandatory = _extract_mandatory_sections(template_raw)
    if mandatory:
        for block in mandatory:
            sections.extend(["", block])
    elif template_raw.strip():
        checklist_lines = [
            line.strip()
            for line in template_raw.splitlines()
            if re.match(r"^\s*[-*]\s*\[[ xX]\]", line)
        ]
        if checklist_lines:
            sections.extend(["", "## Repository PR Checklist (for human review)", ""])
            sections.extend(checklist_lines[:15])

    return "\n".join(sections).rstrip() + "\n"


def _reverify_worktree_state(
    session: dict[str, Any],
    verification: dict[str, Any],
    dco_required: bool,
    runner: CommandRunner,
) -> None:
    """Re-verify worktree integrity at bundle time to prevent post-verify tampering."""
    worktree_path = Path(session["worktree_path"]).resolve()
    if not worktree_path.is_dir():
        raise PolicyGateError(f"Worktree directory missing at bundle time: {worktree_path}")

    status_res = runner(["git", "status", "--porcelain"], worktree_path, 30.0)
    if status_res.returncode != 0:
        raise PolicyGateError(f"git status failed at bundle time: {status_res.stderr.strip()}")
    if status_res.stdout.strip():
        raise PolicyGateError(
            "Worktree was modified after Stage 5 verification (dirty working tree); re-run verify."
        )

    head_res = runner(["git", "rev-parse", "HEAD"], worktree_path, 15.0)
    if head_res.returncode != 0 or not head_res.stdout.strip():
        raise PolicyGateError("Failed to read HEAD SHA at bundle time.")
    current_head = head_res.stdout.strip()
    verified_head = str(verification.get("head_sha") or "")
    base_sha = str(session["base_sha"])

    if current_head == base_sha:
        raise PolicyGateError("Worktree HEAD equals base_sha; no committed fix to bundle.")
    if current_head != verified_head:
        raise PolicyGateError(
            f"Worktree HEAD ({current_head[:12]}) does not match verified HEAD "
            f"({verified_head[:12]}); re-run verify after committing."
        )

    diff_res = runner([*GIT_PLAIN_DIFF, f"{base_sha}..HEAD"], worktree_path, 30.0)
    if diff_res.returncode != 0:
        raise PolicyGateError(f"git diff failed at bundle time: {diff_res.stderr.strip()}")
    if not diff_res.stdout.strip():
        raise PolicyGateError("Committed diff against base_sha is empty at bundle time.")

    diff_leaks = scan_diff_for_leaks(diff_res.stdout)
    if diff_leaks:
        kinds = sorted({f.kind for f in diff_leaks})
        raise PolicyGateError(
            f"Secret or local-path leak detected in added diff lines at bundle time "
            f"({len(diff_leaks)} finding(s): {', '.join(kinds)})."
        )

    if dco_required:
        missing = stage05.check_dco_signoffs(worktree_path, base_sha, runner=runner)
        if missing:
            raise PolicyGateError(
                f"DCO Signed-off-by missing on commit(s) at bundle time: {', '.join(missing)}"
            )


def render_pr_bundle(
    state_dir: Path,
    summary: str | None = None,
    title: str | None = None,
    fork_remote: str | None = None,
    fork_owner: str | None = None,
    runner: CommandRunner = run_cmd,
) -> dict[str, Any]:
    """Run Stage 6, re-verify worktree, scan rendered body for leaks, and return safe commands."""
    session = read_json_state(
        state_dir / "session.json",
        expected_schema_type="session",
        required_keys=("repo", "worktree_path", "branch", "base_sha", "issue"),
    )
    verification = read_json_state(
        state_dir / "verification.json",
        expected_schema_type="verification",
        required_keys=("passed", "head_sha", "diff_stats", "commands"),
    )

    # Reject cross-repo/cross-session verification artifacts
    if (
        (verification.get("repo") is not None and verification.get("repo") != session.get("repo"))
        or (verification.get("branch") is not None and verification.get("branch") != session.get("branch"))
    ):
        raise PolicyGateError(
            f"verification.json ({verification.get('repo')}@{verification.get('branch')}) "
            f"does not match session.json ({session.get('repo')}@{session.get('branch')}); re-run verify."
        )

    if not verification.get("passed", False):
        raise PolicyGateError(
            "Stage 5 verification did not pass; refusing to render PR bundle."
        )
    if not verification.get("commands"):
        raise PolicyGateError(
            "Stage 5 verification recorded zero commands; refusing to render PR bundle."
        )

    # Only use preflight.json if it matches THIS session (never mix state across repos)
    preflight: dict[str, Any] = {"policy": session.get("policy") or {}}
    preflight_path = state_dir / "preflight.json"
    if preflight_path.exists():
        pf_candidate = read_json_state(
            preflight_path,
            expected_schema_type="preflight",
            required_keys=("repo", "issue", "policy"),
        )
        if (
            pf_candidate.get("repo") == session.get("repo")
            and (pf_candidate.get("issue") or {}).get("number") == (session.get("issue") or {}).get("number")
        ):
            preflight = pf_candidate
        elif not session.get("policy"):
            raise PolicyGateError(
                f"preflight.json ({pf_candidate.get('repo')}) does not match "
                f"session.json ({session.get('repo')}); re-run preflight/scaffold."
            )

    dco_required = bool(
        verification.get("dco_required")
        or stage05.resolve_dco_required(session, state_dir)
    )
    _reverify_worktree_state(session, verification, dco_required=dco_required, runner=runner)

    body = render_pr_body(preflight, session, verification, summary=summary)
    leaks = scan_text_for_leaks(body)
    if leaks:
        kinds = sorted({f.kind for f in leaks})
        raise PolicyGateError(
            f"Secret or local-path leak detected in rendered PR body "
            f"({len(leaks)} finding(s): {', '.join(kinds)}). Refusing to write pr_body.md."
        )

    ensure_state_dir(state_dir)
    body_path = write_text_atomic(state_dir / "pr_body.md", body)

    repo_slug = str(session["repo"])
    branch = str(session["branch"])
    target_branch = str(
        session.get("target_branch")
        or (session.get("policy") or {}).get("target_branch")
        or (preflight.get("policy") or {}).get("target_branch")
        or "main"
    )
    worktree_path = str(session["worktree_path"])
    repo_path = str(session.get("repo_path") or worktree_path)
    issue_num = int(session["issue"]["number"])
    raw_title = (title or f"fix: resolve #{issue_num} ({session['issue'].get('title', '')})").strip()
    pr_title = sanitize_title(raw_title, max_len=100)

    remotes = detect_fork_remote(
        Path(worktree_path),
        repo_slug,
        upstream_aliases=session.get("upstream_aliases") or (),
        expected_fork_owner=fork_owner or session.get("fork_owner"),
        runner=runner,
    )
    resolved_fork_remote = fork_remote or session.get("fork_remote") or remotes["fork_remote"]
    resolved_fork_owner = fork_owner or session.get("fork_owner") or remotes["fork_owner"]

    if resolved_fork_remote and is_upstream_remote(
        Path(worktree_path),
        str(resolved_fork_remote),
        repo_slug,
        upstream_aliases=session.get("upstream_aliases") or (),
        runner=runner,
    ):
        raise PolicyGateError(
            f"Remote {resolved_fork_remote!r} points at upstream {repo_slug}, not your fork; "
            "refusing to print a push command for it."
        )

    fork_missing = not (resolved_fork_remote and resolved_fork_owner)
    if fork_missing:
        # gh rejects --remote when a positional <repo> argument is passed; run inside the clone dir
        posix_setup = f"cd {quote_posix(repo_path)} && gh repo fork --remote --remote-name fork"
        ps_setup = (
            f"Push-Location {quote_powershell(repo_path)}; "
            "gh repo fork --remote --remote-name fork; Pop-Location"
        )
        return {
            "pr_body_path": str(body_path),
            "pr_title": pr_title,
            "target_branch": target_branch,
            "fork_missing": True,
            "fork_remote": None,
            "fork_owner": None,
            "fork_setup_posix": posix_setup,
            "fork_setup_powershell": ps_setup,
            "posix_commands": None,
            "powershell_commands": None,
            "body": body,
        }

    head_spec = f"{resolved_fork_owner}:{branch}"
    posix_push = (
        f"git -C {quote_posix(worktree_path)} push -u "
        f"{quote_posix(resolved_fork_remote)} {quote_posix(branch)}"
    )
    posix_pr = (
        f"gh pr create --repo {quote_posix(repo_slug)} "
        f"--base {quote_posix(target_branch)} "
        f"--head {quote_posix(head_spec)} --draft "
        f"--title {quote_posix(pr_title)} "
        f"--body-file {quote_posix(str(body_path))}"
    )

    ps_push = (
        f"git -C {quote_powershell_native(worktree_path)} push -u "
        f"{quote_powershell_native(resolved_fork_remote)} {quote_powershell_native(branch)}"
    )
    ps_pr = (
        f"gh pr create --repo {quote_powershell_native(repo_slug)} "
        f"--base {quote_powershell_native(target_branch)} "
        f"--head {quote_powershell_native(head_spec)} --draft "
        f"--title {quote_powershell_native(pr_title)} "
        f"--body-file {quote_powershell_native(str(body_path))}"
    )

    return {
        "pr_body_path": str(body_path),
        "pr_title": pr_title,
        "target_branch": target_branch,
        "fork_missing": False,
        "fork_remote": resolved_fork_remote,
        "fork_owner": resolved_fork_owner,
        "posix_commands": {"push": posix_push, "pr_create": posix_pr},
        "powershell_commands": {"push": ps_push, "pr_create": ps_pr},
        "body": body,
    }


def build_parser(parser: argparse.ArgumentParser | None = None) -> argparse.ArgumentParser:
    p = parser or argparse.ArgumentParser(
        prog="06_render_pr_bundle.py",
        description="Stage 6: Re-verify commit, render pr_body.md, and print safe fork push/PR commands.",
    )
    p.add_argument(
        "--state-dir",
        type=Path,
        default=Path(DEFAULT_STATE_DIR),
        help=f"Pipeline state directory (default: {DEFAULT_STATE_DIR}).",
    )
    p.add_argument("--summary", default=None, help="Concise PR summary text.")
    p.add_argument("--title", default=None, help="Optional PR title override.")
    p.add_argument("--fork-remote", default=None, help="Optional fork git remote name override.")
    p.add_argument("--fork-owner", default=None, help="Optional fork GitHub owner login override.")
    return p


def main(argv: Sequence[str] | None = None) -> int:
    use_utf8_output()
    args = build_parser().parse_args(argv)
    try:
        result = render_pr_bundle(
            state_dir=args.state_dir,
            summary=args.summary,
            title=args.title,
            fork_remote=args.fork_remote,
            fork_owner=args.fork_owner,
        )
    except (PipelineError, ValueError, OSError) as exc:
        print(f"[stage 6: bundle] BLOCKED: {exc}", file=sys.stderr)
        return 1

    print(f"[stage 6: bundle] Wrote {result['pr_body_path']}")
    if result["fork_missing"]:
        print("\nWARNING: No fork remote detected (refusing to print upstream push command).")
        print("Create a fork remote first, then re-run bundle with --fork-remote / --fork-owner:")
        print(f"  POSIX:      {result['fork_setup_posix']}")
        print(f"  PowerShell: {result['fork_setup_powershell']}")
        return 0

    print("\nHuman-review commands (NOT executed automatically):")
    print("  [POSIX / bash / zsh]")
    print(f"    1. {result['posix_commands']['push']}")
    print(f"    2. {result['posix_commands']['pr_create']}")
    print("  [Windows PowerShell / pwsh]")
    print(f"    1. {result['powershell_commands']['push']}")
    print(f"    2. {result['powershell_commands']['pr_create']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
