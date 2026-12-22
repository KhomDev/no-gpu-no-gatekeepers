"""Stage 6: Render the PR body from verified state artifacts and print
copy-pasteable git push / gh pr create commands for human confirmation.

STRICT HUMAN-IN-THE-LOOP: This script NEVER runs git push, gh pr create,
or any remote GitHub mutation.

Writes: <state_dir>/pr_body.md
"""

from __future__ import annotations

import argparse
import re
import shlex
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

_SCRIPTS_DIR = Path(__file__).resolve().parent
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

from _common import (
    DEFAULT_STATE_DIR,
    PolicyGateError,
    StateError,
    ensure_state_dir,
    read_json_state,
    scan_text_for_leaks,
    write_text_atomic,
)

TICK = "\x60"
FENCE = TICK * 3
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


def _display_command(argv: Sequence[str]) -> str:
    """Format an argv list for public PR logs without exposing local tool home paths."""
    if not argv:
        return ""
    parts = [str(a) for a in argv]
    exe_name = Path(parts[0]).name.lower()
    if exe_name in KNOWN_TOOL_NAMES and (":" in parts[0] or "/" in parts[0] or "\\" in parts[0]):
        parts[0] = Path(parts[0]).name
    return " ".join(parts)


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
    if commands:
        lines.append("")
        lines.append("Commands run locally (CPU-only):")
        for cmd in commands:
            disp = _display_command(cmd.get("argv") or [cmd.get("raw", "")])
            rc = cmd.get("returncode", -1)
            lines.append(
                f"- {TICK}{disp}{TICK} -> exit {TICK}{rc}{TICK} ({cmd.get('duration_sec', 0)}s)"
            )
            snippet = (cmd.get("stdout") or "").strip()
            if snippet:
                trimmed = snippet[:1200] + ("\n... (truncated)" if len(snippet) > 1200 else "")
                lines.append(f"{FENCE}text")
                lines.append(trimmed)
                lines.append(FENCE)
    else:
        lines.append("- No custom verification commands were supplied to Stage 5.")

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

    policy = preflight.get("policy") or {}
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

    if template_raw.strip():
        checklist_lines = [
            line.strip()
            for line in template_raw.splitlines()
            if re.match(r"^\s*[-*]\s*\[[ xX]\]", line)
        ]
        if checklist_lines:
            sections.extend(["", "## Repository PR Checklist (for human review)", ""])
            sections.extend(checklist_lines[:15])

    return "\n".join(sections).rstrip() + "\n"


def render_pr_bundle(
    state_dir: Path,
    summary: str | None = None,
    title: str | None = None,
) -> dict[str, Any]:
    """Run Stage 6, scan rendered body for leaks, write pr_body.md, and return human commands."""
    preflight = read_json_state(
        state_dir / "preflight.json",
        expected_schema_type="preflight",
        required_keys=("repo", "issue", "policy"),
    )
    session = read_json_state(
        state_dir / "session.json",
        expected_schema_type="session",
        required_keys=("repo", "worktree_path", "branch", "issue"),
    )
    verification = read_json_state(
        state_dir / "verification.json",
        expected_schema_type="verification",
        required_keys=("passed", "diff_stats", "commands"),
    )

    if not verification.get("passed", False):
        raise PolicyGateError(
            "Stage 5 verification did not pass; refusing to render PR bundle."
        )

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
    worktree_path = str(session["worktree_path"])
    issue_num = int(session["issue"]["number"])
    pr_title = (title or f"fix: resolve #{issue_num} ({session['issue'].get('title', '')})").strip()
    pr_title = re.sub(r"[\r\n]+", " ", pr_title)[:100]

    push_cmd = f"git -C {shlex.quote(worktree_path)} push -u origin {shlex.quote(branch)}"
    pr_cmd = (
        f"gh pr create --repo {shlex.quote(repo_slug)} "
        f"--head {shlex.quote(branch)} --draft "
        f"--title {shlex.quote(pr_title)} "
        f"--body-file {shlex.quote(str(body_path))}"
    )

    return {
        "pr_body_path": str(body_path),
        "pr_title": pr_title,
        "push_command": push_cmd,
        "pr_create_command": pr_cmd,
        "body": body,
    }


def build_parser(parser: argparse.ArgumentParser | None = None) -> argparse.ArgumentParser:
    p = parser or argparse.ArgumentParser(
        prog="06_render_pr_bundle.py",
        description="Stage 6: Render pr_body.md and print human-review push/PR commands.",
    )
    p.add_argument(
        "--state-dir",
        type=Path,
        default=Path(DEFAULT_STATE_DIR),
        help=f"Pipeline state directory (default: {DEFAULT_STATE_DIR}).",
    )
    p.add_argument("--summary", default=None, help="Concise PR summary text.")
    p.add_argument("--title", default=None, help="Optional PR title override.")
    return p


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        result = render_pr_bundle(
            state_dir=args.state_dir,
            summary=args.summary,
            title=args.title,
        )
    except (PolicyGateError, StateError, ValueError) as exc:
        print(f"[stage 6: bundle] BLOCKED: {exc}", file=sys.stderr)
        return 1

    print(f"[stage 6: bundle] Wrote {result['pr_body_path']}")
    print("\nHuman-review commands (NOT executed automatically):")
    print(f"  1. {result['push_command']}")
    print(f"  2. {result['pr_create_command']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
