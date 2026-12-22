"""Stage 3: Inspect repo CONTRIBUTING docs, AGENTS.md, PR templates, CLA/DCO gates,
maintainer-approval rules, target branch rules, and overlapping open PRs before
writing code.

Emits deterministic verdict: GO | COMMENT_FIRST | SKIP | UNVERIFIED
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
    re.compile(r"(?i)do\s+not\s+open\s+a\s+(?:code\s+)?pull\s+request\s+unless\s+a\s+maintainer"),
    re.compile(r"(?i)unless\s+a\s+maintainer\s+(?:has\s+)?explicitly\s+(?:asked|requested|approved)"),
    re.compile(r"(?i)maintainer\s+has\s+not\s+asked\s+for\s+contributions"),
    re.compile(r"(?i)before\s+opening\s+a\s+pull\s+request"),
    re.compile(r"(?i)maintainer\s+approval"),
    re.compile(r"(?i)ask\s+(?:a\s+)?maintainer\s+(?:first|before)"),
    re.compile(r"(?i)do\s+not\s+submit\s+unsolicited\s+(?:pull\s+requests|prs)"),
    re.compile(r"(?i)wait\s+for\s+(?:a\s+)?maintainer"),
    re.compile(r"(?i)request\s+(?:approval|permission)\s+before\s+(?:submitting|opening)"),
    re.compile(r"(?i)discuss\s+(?:it\s+)?in\s+(?:an\s+)?issue\s+first"),
)
NO_UNSOLICITED_REVIEWS_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"(?i)do\s+not\s+post\s+unsolicited\s+code\s+reviews"),
    re.compile(r"(?i)post\s+long\s+agent-written\s+reviews\s+on\s+other\s+people"),
)
NO_TRIVIAL_PRS_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"(?i)do\s+not\s+submit\s+trivial\s+fixes"),
    re.compile(r"(?i)limit\s+your\s+open\s+prs\s+to\s+1"),
)
TARGET_DEV_BRANCH_RE = re.compile(
    r"(?i)target(?:s|ing)?\s+(?:the\s+)?[\x60'\"]?dev[\x60'\"]?\s+branch"
)
PRESERVE_SECTION_RE = re.compile(
    r"(?i)(?:do\s+not\s+delete\s+this\s+section|ai\s+usage\s+disclosure|do\s+not\s+delete\s+the\s+contributor\s+license\s+agreement)"
)


def detect_policy_signals(
    contributing_text: str,
    pr_template_text: str,
    agents_text: str = "",
    default_branch: str = "main",
) -> dict[str, Any]:
    """Deterministically extract CLA, DCO, maintainer-gate, target branch, and template markers."""
    combined = f"{contributing_text}\n{agents_text}\n{pr_template_text}"
    cla_required = any(p.search(combined) for p in CLA_PATTERNS)
    dco_required = any(p.search(combined) for p in DCO_PATTERNS)
    maintainer_approval = any(p.search(combined) for p in MAINTAINER_APPROVAL_PATTERNS)
    no_unsolicited_reviews = any(p.search(combined) for p in NO_UNSOLICITED_REVIEWS_PATTERNS)
    no_trivial_prs = any(p.search(combined) for p in NO_TRIVIAL_PRS_PATTERNS)
    has_human_marker = bool(re.search(r"(?m)^\s*(?:#+\s*)?HUMAN\s*:", pr_template_text))
    has_agent_marker = bool(re.search(r"(?m)^\s*(?:#+\s*)?AGENT\s*:", pr_template_text))
    has_mandatory_sections = bool(PRESERVE_SECTION_RE.search(pr_template_text))
    target_branch = "dev" if TARGET_DEV_BRANCH_RE.search(combined) else default_branch

    return {
        "cla_required": cla_required,
        "dco_required": dco_required,
        "maintainer_approval_required": maintainer_approval,
        "no_unsolicited_reviews": no_unsolicited_reviews,
        "no_trivial_prs": no_trivial_prs,
        "has_human_agent_markers": has_human_marker and has_agent_marker,
        "has_human_marker": has_human_marker,
        "has_agent_marker": has_agent_marker,
        "has_mandatory_template_sections": has_mandatory_sections,
        "target_branch": target_branch,
    }


def _find_first_existing(repo_path: Path, relative_paths: Sequence[str]) -> Path | None:
    for rel in relative_paths:
        candidate = repo_path / rel
        if candidate.is_file():
            return candidate
    return None


def _read_local_policy_files(
    repo_path: Path | None,
) -> tuple[list[str], str, str | None, str, str]:
    """Read contributing docs (including docs/contributing/README.md), AGENTS.md, and PR template."""
    if repo_path is None or not repo_path.is_dir():
        return [], "", None, "", ""

    contrib_paths: list[str] = []
    contrib_chunks: list[str] = []
    for rel in (
        "CONTRIBUTING.md",
        ".github/CONTRIBUTING.md",
        "docs/CONTRIBUTING.md",
        "docs/contributing/README.md",
        "docs/contributing/overview.md",
    ):
        cand = repo_path / rel
        if cand.is_file():
            contrib_paths.append(rel)
            contrib_chunks.append(cand.read_text(encoding="utf-8", errors="replace"))
    contrib_text = "\n\n".join(contrib_chunks)

    agents_path = repo_path / "AGENTS.md"
    agents_text = (
        agents_path.read_text(encoding="utf-8", errors="replace") if agents_path.is_file() else ""
    )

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
        contrib_paths,
        contrib_text,
        str(template_path.relative_to(repo_path)).replace("\\", "/") if template_path else None,
        template_text,
        agents_text,
    )


def _fetch_open_prs(
    slug: str,
    issue_number: int,
    include_files: bool,
    runner: CommandRunner,
    pr_limit: int = 20,
) -> tuple[list[dict[str, Any]], str | None]:
    fields = "number,title,body,url,files" if include_files else "number,title,body,url"
    res = runner(
        [
            "gh",
            "pr",
            "list",
            "--repo",
            slug,
            "--state",
            "open",
            "--search",
            str(int(issue_number)),
            "--limit",
            str(pr_limit),
            "--json",
            fields,
        ],
        None,
        45.0,
    )
    if res.returncode != 0 or res.timed_out:
        msg = res.stderr.strip() or f"gh pr list exited with {res.returncode}"
        return [], msg
    try:
        parsed = json.loads(res.stdout or "[]")
    except json.JSONDecodeError as exc:
        return [], f"Invalid JSON from gh pr list: {exc}"
    if not isinstance(parsed, list):
        return [], "Unexpected non-list JSON from gh pr list."
    return [p for p in parsed if isinstance(p, dict)], None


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


def build_maintainer_comment_draft(
    repo_slug: str,
    issue_number: int,
    issue_title: str,
    target_branch: str = "main",
) -> str:
    """Create an honest, human-reviewable maintainer check comment (never auto-posted).

    Makes zero unverified claims (no local reproduction has been run at preflight time).
    """
    return (
        f"Hi maintainers - before putting together a PR for #{issue_number} ({issue_title}) "
        f"in {repo_slug}, could you confirm whether this issue is open for an external fix "
        f"and whether you have any preferred scope or target branch (e.g., {target_branch})?\n\n"
        "I have not opened a PR yet and want to follow your contribution guidelines."
    )


def preflight_policy(
    state_dir: Path,
    repo_slug: str | None = None,
    issue_number: int | None = None,
    issue_title: str | None = None,
    target_files: Sequence[str] = (),
    skip_gh: bool = False,
    output_path: Path | None = None,
    policy_cache: dict[str, tuple[list[str], str, str | None, str, str]] | None = None,
    runner: CommandRunner = run_cmd,
) -> dict[str, Any]:
    """Run Stage 3 and write <state_dir>/preflight.json (or output_path)."""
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
    manifest_default_branch = str(
        (repo_entry or {}).get("default_branch") or "main"
    )

    if policy_cache is not None and repo_slug in policy_cache:
        contrib_paths, contrib_text, template_rel, template_text, agents_text = policy_cache[
            repo_slug
        ]
    else:
        policy_tuple = _read_local_policy_files(repo_path)
        if policy_cache is not None:
            policy_cache[repo_slug] = policy_tuple
        contrib_paths, contrib_text, template_rel, template_text, agents_text = policy_tuple
    signals = detect_policy_signals(
        contrib_text,
        template_text,
        agents_text=agents_text,
        default_branch=manifest_default_branch,
    )

    # Union with manifest-level policy flags so known requirements are never missed
    if repo_entry:
        if repo_entry.get("dco_required"):
            signals["dco_required"] = True
        if repo_entry.get("cla_required"):
            signals["cla_required"] = True
        if repo_entry.get("outside_prs_policy") == "maintainer_approval":
            signals["maintainer_approval_required"] = True
        if repo_entry.get("review_policy") == "no_unsolicited_agent_reviews":
            signals["no_unsolicited_reviews"] = True

    gh_checked = not skip_gh
    gh_error: str | None = None
    open_prs: list[dict[str, Any]] = []
    if not skip_gh:
        open_prs, gh_error = _fetch_open_prs(
            repo_slug,
            issue_number=issue_number,
            include_files=bool(target_files),
            runner=runner,
        )
        if gh_error is not None:
            gh_checked = False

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
        reasons.append(
            "Repository policy requires maintainer approval/request before opening a PR."
        )
        maintainer_draft = build_maintainer_comment_draft(
            repo_slug,
            issue_number,
            issue_title,
            target_branch=signals["target_branch"],
        )
    elif not gh_checked:
        verdict = "UNVERIFIED"
        if skip_gh:
            reasons.append(
                "Competing open PR check not run (--skip-gh); cannot emit GO without live check."
            )
        else:
            reasons.append(
                f"Competing open PR check failed ({gh_error}); cannot emit GO."
            )
    else:
        verdict = "GO"
        reasons.append("No competing open PRs or maintainer-before-PR gate detected.")

    if signals["cla_required"]:
        reasons.append("Notice: Repository requires a CLA (preserve CLA section in PR template).")
    if signals["dco_required"]:
        reasons.append("Notice: Repository requires DCO sign-off (use git commit -s / Signed-off-by:).")
    if signals["no_unsolicited_reviews"]:
        reasons.append("Notice: Repository bans unsolicited third-party / agent PR reviews.")
    if signals["no_trivial_prs"]:
        reasons.append("Notice: Repository restricts trivial/one-off PRs (limit open PRs).")
    if signals["target_branch"] != "main":
        reasons.append(f"Notice: Target base branch is {signals['target_branch']!r}.")

    payload: dict[str, Any] = {
        "verdict": verdict,
        "reasons": reasons,
        "repo": repo_slug,
        "gh_checked": gh_checked,
        "gh_error": gh_error,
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
            "contributing_paths": contrib_paths,
            "pr_template_path": template_rel,
            "pr_template_raw": template_text,
        },
        "competing_prs": {
            "direct_issue_refs": direct_refs,
            "file_overlaps": file_overlaps,
        },
        "maintainer_comment_draft": maintainer_draft,
    }
    dest = output_path if output_path is not None else (state_dir / "preflight.json")
    write_json_atomic(dest, payload, schema_type="preflight")
    return payload


def build_parser(parser: argparse.ArgumentParser | None = None) -> argparse.ArgumentParser:
    p = parser or argparse.ArgumentParser(
        prog="03_preflight_policy.py",
        description="Stage 3: Check CONTRIBUTING docs, PR template, and competing PRs.",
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
        help="Skip live gh open-PR check (emits UNVERIFIED instead of GO unless SKIP/COMMENT_FIRST).",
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
