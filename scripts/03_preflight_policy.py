"""Stage 3: Inspect repo CONTRIBUTING.md, PR templates, CLA/DCO gates,
maintainer-approval rules, and overlapping open PRs before writing code.

Emits deterministic verdict: GO | COMMENT_FIRST | SKIP
Writes: <state_dir>/preflight.json (schema_type="preflight")
"""

from __future__ import annotations

import argparse
import json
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
    CommandRunner,
    StateError,
    ensure_state_dir,
    read_json_state,
    run_cmd,
    validate_repo_slug,
    write_json_atomic,
)

CLA_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"(?i)contributor\s+license\s+agreement"),
    re.compile(r"\bCLA\b"),
)
DCO_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"(?i)developer\s+certificate\s+of\s+origin"),
    re.compile(r"(?i)signed-off-by"),
    re.compile(r"(?i)git\s+commit\s+-s"),
    re.compile(r"\bDCO\b"),
)
MAINTAINER_APPROVAL_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"(?i)before\s+opening\s+a\s+pull\s+request"),
    re.compile(r"(?i)maintainer\s+approval"),
    re.compile(r"(?i)ask\s+(?:a\s+)?maintainer\s+(?:first|before)"),
    re.compile(r"(?i)do\s+not\s+submit\s+unsolicited\s+(?:pull\s+requests|prs)"),
    re.compile(r"(?i)wait\s+for\s+(?:a\s+)?maintainer"),
    re.compile(r"(?i)request\s+(?:approval|permission)\s+before\s+(?:submitting|opening)"),
    re.compile(r"(?i)discuss\s+(?:it\s+)?in\s+(?:an\s+)?issue\s+first"),
)


def detect_policy_signals(
    contributing_text: str,
    pr_template_text: str,
) -> dict[str, Any]:
    """Deterministically extract CLA, DCO, maintainer-gate, and template markers."""
    combined = f"{contributing_text}\n{pr_template_text}"
    cla_required = any(p.search(combined) for p in CLA_PATTERNS)
    dco_required = any(p.search(combined) for p in DCO_PATTERNS)
    maintainer_approval = any(p.search(combined) for p in MAINTAINER_APPROVAL_PATTERNS)
    has_human_marker = bool(re.search(r"(?m)^\s*(?:#+\s*)?HUMAN\s*:", pr_template_text))
    has_agent_marker = bool(re.search(r"(?m)^\s*(?:#+\s*)?AGENT\s*:", pr_template_text))
    return {
        "cla_required": cla_required,
        "dco_required": dco_required,
        "maintainer_approval_required": maintainer_approval,
        "has_human_agent_markers": has_human_marker and has_agent_marker,
        "has_human_marker": has_human_marker,
        "has_agent_marker": has_agent_marker,
    }


def _find_first_existing(repo_path: Path, relative_paths: Sequence[str]) -> Path | None:
    for rel in relative_paths:
        candidate = repo_path / rel
        if candidate.is_file():
            return candidate
    return None


def _read_local_policy_files(repo_path: Path | None) -> tuple[str | None, str, str | None, str]:
    if repo_path is None or not repo_path.is_dir():
        return None, "", None, ""
    contrib_path = _find_first_existing(
        repo_path,
        ("CONTRIBUTING.md", ".github/CONTRIBUTING.md", "docs/CONTRIBUTING.md"),
    )
    contrib_text = contrib_path.read_text(encoding="utf-8", errors="replace") if contrib_path else ""

    template_path = _find_first_existing(
        repo_path,
        (
            ".github/PULL_REQUEST_TEMPLATE.md",
            ".github/pull_request_template.md",
            "PULL_REQUEST_TEMPLATE.md",
        ),
    )
    if template_path is None:
        tpl_dir = repo_path / ".github" / "PULL_REQUEST_TEMPLATE"
        if tpl_dir.is_dir():
            md_files = sorted(tpl_dir.glob("*.md"))
            if md_files:
                template_path = md_files[0]

    template_text = (
        template_path.read_text(encoding="utf-8", errors="replace") if template_path else ""
    )
    return (
        str(contrib_path.relative_to(repo_path)) if contrib_path else None,
        contrib_text,
        str(template_path.relative_to(repo_path)) if template_path else None,
        template_text,
    )


def _fetch_open_prs(slug: str, runner: CommandRunner, pr_limit: int = 50) -> list[dict[str, Any]]:
    res = runner(
        [
            "gh",
            "pr",
            "list",
            "--repo",
            slug,
            "--state",
            "open",
            "--limit",
            str(pr_limit),
            "--json",
            "number,title,body,url,files",
        ],
        None,
        45.0,
    )
    if res.returncode != 0:
        return []
    try:
        parsed = json.loads(res.stdout or "[]")
    except json.JSONDecodeError:
        return []
    return [p for p in parsed if isinstance(p, dict)] if isinstance(parsed, list) else []


def _find_overlapping_prs(
    issue_number: int,
    target_files: Sequence[str],
    open_prs: Sequence[dict[str, Any]],
) -> tuple[list[int], list[dict[str, Any]]]:
    issue_re = re.compile(rf"(?<!\d)#{int(issue_number)}(?!\d)")
    normalized_targets = {f.replace("\\", "/").lstrip("./") for f in target_files if f.strip()}
    direct_refs: list[int] = []
    file_overlaps: list[dict[str, Any]] = []

    for pr in open_prs:
        pr_num = pr.get("number")
        if not isinstance(pr_num, int):
            continue
        text = f"{pr.get('title') or ''}\n{pr.get('body') or ''}"
        if issue_re.search(text):
            direct_refs.append(pr_num)

        if normalized_targets:
            pr_files: set[str] = set()
            for f_item in pr.get("files") or []:
                if isinstance(f_item, str):
                    pr_files.add(f_item.replace("\\", "/").lstrip("./"))
                elif isinstance(f_item, dict) and isinstance(f_item.get("path"), str):
                    pr_files.add(f_item["path"].replace("\\", "/").lstrip("./"))
            overlap = sorted(normalized_targets & pr_files)
            if overlap:
                file_overlaps.append({"pr_number": pr_num, "files": overlap})

    return sorted(set(direct_refs)), file_overlaps


def build_maintainer_comment_draft(repo_slug: str, issue_number: int, issue_title: str) -> str:
    """Create a concise, human-reviewable maintainer check comment (never auto-posted)."""
    return (
        f"Hi maintainers - I verified a minimal CPU-only reproduction for #{issue_number} "
        f"({issue_title}) in {repo_slug}.\n\n"
        "Before opening a PR, could you confirm whether you are accepting an external fix for "
        "this issue and if you have any preferred approach or scope constraints? "
        "If so, I can submit a minimal patch with a targeted unit test."
    )


def preflight_policy(
    state_dir: Path,
    repo_slug: str | None = None,
    issue_number: int | None = None,
    issue_title: str | None = None,
    target_files: Sequence[str] = (),
    skip_gh: bool = False,
    runner: CommandRunner = run_cmd,
) -> dict[str, Any]:
    """Run Stage 3 and write <state_dir>/preflight.json."""
    repos_state = read_json_state(
        state_dir / "repos.json",
        expected_schema_type="repos",
        required_keys=("repos",),
    )
    ensure_state_dir(state_dir)

    selected_candidate: dict[str, Any] | None = None
    if repo_slug is None or issue_number is None:
        cand_state = read_json_state(
            state_dir / "candidates.json",
            expected_schema_type="candidates",
            required_keys=("candidates",),
        )
        candidates = cand_state["candidates"]
        if not candidates:
            raise StateError("No candidates available in candidates.json; specify --repo and --issue.")
        if repo_slug is not None:
            slug_norm = validate_repo_slug(repo_slug)
            matches = [c for c in candidates if c.get("repo") == slug_norm]
            if not matches:
                raise StateError(f"No candidate found for repo {slug_norm} in candidates.json.")
            selected_candidate = matches[0]
        else:
            selected_candidate = candidates[0]
        repo_slug = validate_repo_slug(selected_candidate["repo"])
        issue_number = int(selected_candidate["number"])
        issue_title = issue_title or str(selected_candidate.get("title") or f"Issue #{issue_number}")
    else:
        repo_slug = validate_repo_slug(repo_slug)
        issue_number = int(issue_number)
        issue_title = issue_title or f"Issue #{issue_number}"

    repo_entry = next((r for r in repos_state["repos"] if r["slug"] == repo_slug), None)
    repo_path = Path(repo_entry["local_path"]) if repo_entry and repo_entry.get("local_path") else None

    contrib_rel, contrib_text, template_rel, template_text = _read_local_policy_files(repo_path)
    signals = detect_policy_signals(contrib_text, template_text)

    open_prs = [] if skip_gh else _fetch_open_prs(repo_slug, runner=runner)
    direct_refs, file_overlaps = _find_overlapping_prs(issue_number, target_files, open_prs)

    reasons: list[str] = []
    maintainer_draft: str | None = None

    if direct_refs or file_overlaps:
        verdict = "SKIP"
        if direct_refs:
            reasons.append(
                f"Competing open PR(s) already reference #{issue_number}: "
                + ", ".join(f"#{n}" for n in direct_refs)
            )
        if file_overlaps:
            overlap_desc = "; ".join(
                f"PR #{item['pr_number']} touches {', '.join(item['files'])}"
                for item in file_overlaps
            )
            reasons.append(f"Competing open PR file overlap: {overlap_desc}")
    elif signals["maintainer_approval_required"]:
        verdict = "COMMENT_FIRST"
        reasons.append("Repository policy requires maintainer approval/discussion before opening a PR.")
        maintainer_draft = build_maintainer_comment_draft(repo_slug, issue_number, issue_title)
    else:
        verdict = "GO"
        reasons.append("No competing open PRs or maintainer-before-PR gate detected.")

    if signals["cla_required"]:
        reasons.append("Notice: Repository mentions a CLA requirement.")
    if signals["dco_required"]:
        reasons.append("Notice: Repository mentions DCO / Signed-off-by commits (git commit -s).")

    payload: dict[str, Any] = {
        "verdict": verdict,
        "reasons": reasons,
        "repo": repo_slug,
        "issue": {
            "number": issue_number,
            "title": issue_title,
            "url": (
                selected_candidate["url"]
                if selected_candidate and selected_candidate.get("url")
                else f"https://github.com/{repo_slug}/issues/{issue_number}"
            ),
        },
        "policy": {
            **signals,
            "contributing_path": contrib_rel,
            "pr_template_path": template_rel,
            "pr_template_raw": template_text,
        },
        "competing_prs": {
            "direct_issue_refs": direct_refs,
            "file_overlaps": file_overlaps,
        },
        "maintainer_comment_draft": maintainer_draft,
    }
    write_json_atomic(state_dir / "preflight.json", payload, schema_type="preflight")
    return payload


def build_parser(parser: argparse.ArgumentParser | None = None) -> argparse.ArgumentParser:
    p = parser or argparse.ArgumentParser(
        prog="03_preflight_policy.py",
        description="Stage 3: Check CONTRIBUTING.md, PR template, and competing PRs.",
    )
    p.add_argument(
        "--state-dir",
        type=Path,
        default=Path(DEFAULT_STATE_DIR),
        help=f"Pipeline state directory (default: {DEFAULT_STATE_DIR}).",
    )
    p.add_argument("--repo", help="Target owner/repo slug (defaults to top candidate).")
    p.add_argument("--issue", type=int, help="Target issue number (defaults to top candidate).")
    p.add_argument("--title", help="Optional issue title override.")
    p.add_argument(
        "--target-file",
        action="append",
        default=[],
        dest="target_files",
        help="Optional repo-relative file path to check for open PR overlap (repeatable).",
    )
    p.add_argument(
        "--skip-gh",
        action="store_true",
        help="Skip live gh open-PR check (local policy files only).",
    )
    return p


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    payload = preflight_policy(
        state_dir=args.state_dir,
        repo_slug=args.repo,
        issue_number=args.issue,
        issue_title=args.title,
        target_files=args.target_files,
        skip_gh=args.skip_gh,
    )
    print(
        f"[stage 3: preflight] {payload['repo']}#{payload['issue']['number']} "
        f"-> verdict={payload['verdict']} -> {args.state_dir / 'preflight.json'}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
