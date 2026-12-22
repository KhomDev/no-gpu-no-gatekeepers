"""Stage 3: Inspect repo CONTRIBUTING docs, AGENTS.md, PR templates, CLA/DCO gates,
maintainer-approval / required-label rules, target branch rules, issue state/assignees,
and overlapping open PRs before writing code.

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
    PipelineError,
    StateError,
    ensure_state_dir,
    read_json_state,
    run_cmd,
    use_utf8_output,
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
PURE_AGENT_PRS_BANNED_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"(?i)pure[\s-]+agent\s+prs?\s+are\s+not\s+allowed"),
    re.compile(r"(?i)fully\s+autonomous\s+agent[^.\n]*(?:do\s+not\s+contribute|without\s+human)"),
)
PR_CHECKLIST_SKILL_RE = re.compile(
    r"(?i)pr-checklist[^\n]*\bmandatory\s+for\s+agents|before\s+opening\s+a\s+pr\b[^\n]*pr-checklist"
)
TARGET_DEV_BRANCH_RE = re.compile(
    r"(?i)target(?:s|ing)?\s+(?:the\s+)?[\x60'\"]?dev[\x60'\"]?\s+branch"
)
PRESERVE_SECTION_RE = re.compile(
    r"(?i)(?:do\s+not\s+delete\s+this\s+section|ai\s+usage\s+disclosure|do\s+not\s+delete\s+the\s+contributor\s+license\s+agreement)"
)
LABEL_GATE_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "contributions-welcome",
        re.compile(r"(?i)contributions-welcome"),
    ),
    (
        "ready-for-dev",
        re.compile(
            r"(?i)(?:must\s+carry\s+the\s+[\x60'\"]?ready-for-dev[\x60'\"]?\s+label|"
            r"labeled\s+[\x60'\"]?ready-for-dev[\x60'\"]?\s+before\s+opening)"
        ),
    ),
)
# Lines about automated dependency cooldowns (e.g. Dependabot) are NOT human-PR maintainer gates
_NON_HUMAN_PR_POLICY_RE = re.compile(r"(?i)\b(?:dependabot|cooldown|release-age)\b")


# GitHub cannot search open PRs by file path, so --target-file reads the newest N PRs.
DEFAULT_PR_SCAN_LIMIT = 100


def _strip_non_human_pr_policy_paragraphs(text: str) -> str:
    """Exclude Dependabot/cooldown paragraphs when checking human PR maintainer-approval gates."""
    if not text:
        return ""
    paragraphs = re.split(r"\n\s*\n", text)
    kept: list[str] = []
    for para in paragraphs:
        if _NON_HUMAN_PR_POLICY_RE.search(para):
            continue
        kept.append(para)
    return "\n\n".join(kept)


def detect_policy_signals(
    contributing_text: str,
    pr_template_text: str,
    agents_text: str = "",
    default_branch: str = "main",
) -> dict[str, Any]:
    """Deterministically extract CLA, DCO, maintainer-gate, label-gate, target branch, and template markers."""
    combined = f"{contributing_text}\n{agents_text}\n{pr_template_text}"
    human_policy_text = (
        f"{_strip_non_human_pr_policy_paragraphs(contributing_text)}\n"
        f"{_strip_non_human_pr_policy_paragraphs(agents_text)}\n"
        f"{_strip_non_human_pr_policy_paragraphs(pr_template_text)}"
    )
    cla_required = any(p.search(combined) for p in CLA_PATTERNS)
    dco_required = any(p.search(combined) for p in DCO_PATTERNS)
    maintainer_approval = any(p.search(human_policy_text) for p in MAINTAINER_APPROVAL_PATTERNS)
    no_unsolicited_reviews = any(p.search(combined) for p in NO_UNSOLICITED_REVIEWS_PATTERNS)
    no_trivial_prs = any(p.search(combined) for p in NO_TRIVIAL_PRS_PATTERNS)
    pure_agent_prs_banned = any(p.search(combined) for p in PURE_AGENT_PRS_BANNED_PATTERNS)
    pr_checklist_required = bool(PR_CHECKLIST_SKILL_RE.search(combined))
    has_human_marker = bool(re.search(r"(?m)^\s*(?:#+\s*)?HUMAN\s*:", pr_template_text))
    has_agent_marker = bool(re.search(r"(?m)^\s*(?:#+\s*)?AGENT\s*:", pr_template_text))
    has_mandatory_sections = bool(PRESERVE_SECTION_RE.search(pr_template_text))
    target_branch = "dev" if TARGET_DEV_BRANCH_RE.search(combined) else default_branch

    required_issue_labels = [
        lbl for lbl, pat in LABEL_GATE_PATTERNS if pat.search(combined)
    ]

    return {
        "cla_required": cla_required,
        "dco_required": dco_required,
        "maintainer_approval_required": maintainer_approval,
        "required_issue_labels": required_issue_labels,
        "no_unsolicited_reviews": no_unsolicited_reviews,
        "no_trivial_prs": no_trivial_prs,
        "pure_agent_prs_banned": pure_agent_prs_banned,
        "pr_checklist_required": pr_checklist_required,
        "has_human_agent_markers": has_human_marker and has_agent_marker,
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


def _fetch_issue_meta(
    slug: str,
    issue_number: int,
    runner: CommandRunner,
) -> tuple[dict[str, Any] | None, str | None]:
    res = runner(
        [
            "gh",
            "issue",
            "view",
            str(int(issue_number)),
            "--repo",
            slug,
            "--json",
            "state,labels,assignees",
        ],
        None,
        30.0,
    )
    if res.returncode != 0 or res.timed_out:
        msg = res.stderr.strip() or f"gh issue view exited with {res.returncode}"
        return None, msg
    try:
        parsed = json.loads(res.stdout or "{}")
    except json.JSONDecodeError as exc:
        return None, f"Invalid JSON from gh issue view: {exc}"
    if not isinstance(parsed, dict):
        return None, "Unexpected non-object JSON from gh issue view."
    if not isinstance(parsed.get("state"), str) or not parsed["state"].strip():
        return None, "gh issue view returned no issue state."
    return parsed, None


def _extract_label_names(labels: Any) -> list[str]:
    if not isinstance(labels, list):
        return []
    names: list[str] = []
    for item in labels:
        if isinstance(item, str) and item.strip():
            names.append(item.strip().lower())
        elif isinstance(item, dict) and isinstance(item.get("name"), str) and item["name"].strip():
            names.append(item["name"].strip().lower())
    return names


def _fetch_open_prs(
    slug: str,
    issue_number: int,
    include_files: bool,
    runner: CommandRunner,
    pr_limit: int = 20,
    file_overlap_limit: int = DEFAULT_PR_SCAN_LIMIT,
) -> tuple[list[dict[str, Any]], str | None, bool]:
    """Return (open PRs, error, truncated).

    truncated is True when the repo has more open PRs than the file-overlap scan read.
    """
    truncated = False
    # 1. Targeted search for PRs referencing this issue number (fast path)
    search_fields = "number,title,body,url,files" if include_files else "number,title,body,url"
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
            search_fields,
        ],
        None,
        45.0,
    )
    if res.returncode != 0 or res.timed_out:
        msg = res.stderr.strip() or f"gh pr list exited with {res.returncode}"
        return [], msg, False
    try:
        parsed = json.loads(res.stdout or "[]")
    except json.JSONDecodeError as exc:
        return [], f"Invalid JSON from gh pr list: {exc}", False
    if not isinstance(parsed, list):
        return [], "Unexpected non-list JSON from gh pr list.", False

    by_num: dict[int, dict[str, Any]] = {}
    for pr in parsed:
        if isinstance(pr, dict) and isinstance(pr.get("number"), int):
            by_num[pr["number"]] = pr

    # 2. When --target-file is specified, also scan recent open PRs WITHOUT --search
    # so open PRs editing the same file without mentioning the issue number are caught.
    if include_files:
        res_files = runner(
            [
                "gh",
                "pr",
                "list",
                "--repo",
                slug,
                "--state",
                "open",
                "--limit",
                str(file_overlap_limit),
                "--json",
                "number,title,body,url,files",
            ],
            None,
            45.0,
        )
        if res_files.returncode != 0 or res_files.timed_out:
            msg = res_files.stderr.strip() or f"gh pr list (files) exited with {res_files.returncode}"
            return [], msg, False
        try:
            parsed_files = json.loads(res_files.stdout or "[]")
        except json.JSONDecodeError as exc:
            return [], f"Invalid JSON from gh pr list (files): {exc}", False
        if not isinstance(parsed_files, list):
            return [], "Unexpected non-list JSON from gh pr list (files).", False
        truncated = len(parsed_files) >= file_overlap_limit
        for pr in parsed_files:
            if isinstance(pr, dict) and isinstance(pr.get("number"), int):
                by_num[pr["number"]] = pr

    return list(by_num.values()), None, truncated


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
    issue_labels: Sequence[str] = (),
    target_files: Sequence[str] = (),
    skip_gh: bool = False,
    pr_scan_limit: int = DEFAULT_PR_SCAN_LIMIT,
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
    manifest_default_branch = str((repo_entry or {}).get("default_branch") or "main")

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
        manifest_req_labels = [
            str(lbl).strip().lower()
            for lbl in (repo_entry.get("required_issue_labels") or [])
            if str(lbl).strip()
        ]
        if manifest_req_labels:
            merged_labels = list(dict.fromkeys([*signals["required_issue_labels"], *manifest_req_labels]))
            signals["required_issue_labels"] = merged_labels

    gh_checked = not skip_gh
    gh_error: str | None = None
    open_prs: list[dict[str, Any]] = []
    issue_state: str = "UNKNOWN"
    labels_known = bool(issue_labels) or selected_candidate is not None
    pr_scan_truncated = False
    issue_assignees: list[str] = []
    resolved_labels: list[str] = [lbl.strip().lower() for lbl in issue_labels if lbl.strip()]
    if selected_candidate and isinstance(selected_candidate.get("labels"), list):
        resolved_labels = list(
            dict.fromkeys([*resolved_labels, *_extract_label_names(selected_candidate["labels"])])
        )

    if not skip_gh:
        issue_meta, issue_err = _fetch_issue_meta(repo_slug, issue_number, runner=runner)
        if issue_meta is not None:
            issue_state = str(issue_meta["state"]).strip().upper()
            # Live labels replace mined ones: a gate label may have been removed since.
            resolved_labels = _extract_label_names(issue_meta.get("labels", []))
            labels_known = True
            raw_assignees = issue_meta.get("assignees") or []
            if isinstance(raw_assignees, list):
                for a in raw_assignees:
                    if isinstance(a, dict) and a.get("login"):
                        issue_assignees.append(str(a["login"]))
                    elif isinstance(a, str) and a.strip():
                        issue_assignees.append(a.strip())

        open_prs, pr_err, pr_scan_truncated = _fetch_open_prs(
            repo_slug,
            issue_number=issue_number,
            include_files=bool(target_files),
            runner=runner,
            file_overlap_limit=pr_scan_limit,
        )
        # Either lookup failing means the live check is incomplete, so GO is off the table.
        gh_error = "; ".join(err for err in (issue_err, pr_err) if err) or None
        gh_checked = gh_error is None

    direct_refs, file_overlaps = _find_overlapping_prs(issue_number, target_files, open_prs)

    req_labels = signals["required_issue_labels"]
    has_required_label = bool(req_labels and (set(resolved_labels) & set(req_labels)))
    missing_required_label = bool(req_labels and labels_known and not has_required_label)

    # For label-gated repos (e.g. transformers with contributions-welcome), having the
    # required label satisfies the maintainer-approval gate.
    effective_maintainer_gate = (
        signals["maintainer_approval_required"] and not has_required_label
    ) or missing_required_label

    reasons: list[str] = []
    maintainer_draft: str | None = None

    if issue_state not in ("OPEN", "UNKNOWN"):
        verdict = "SKIP"
        reasons.append(f"Issue #{issue_number} is not open (state={issue_state}).")
    elif issue_assignees:
        verdict = "SKIP"
        reasons.append(
            f"Issue #{issue_number} is already assigned to: {', '.join(issue_assignees)}."
        )
    elif direct_refs or file_overlaps:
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
    elif effective_maintainer_gate:
        verdict = "COMMENT_FIRST"
        if missing_required_label:
            reasons.append(
                f"Repository requires issue label ({', '.join(req_labels)}) before opening a PR; "
                f"issue labels are {resolved_labels or ['<none>']}."
            )
        else:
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
                "Live issue and competing PR checks not run (--skip-gh); cannot emit GO."
            )
        else:
            reasons.append(
                f"Live issue/PR check failed ({gh_error}); cannot emit GO."
            )
    else:
        verdict = "GO"
        if has_required_label:
            reasons.append(
                f"Issue carries required welcome label ({', '.join(sorted(set(resolved_labels) & set(req_labels)))}) "
                "and no competing open PRs were detected."
            )
        else:
            reasons.append("No competing open PRs or maintainer-before-PR gate detected.")

    if signals["cla_required"]:
        reasons.append("Notice: Repository requires a CLA (preserve CLA section in PR template).")
    if signals["dco_required"]:
        reasons.append("Notice: Repository requires DCO sign-off (use git commit -s / Signed-off-by:).")
    if signals["no_unsolicited_reviews"]:
        reasons.append("Notice: Repository bans unsolicited third-party / agent PR reviews.")
    if signals["no_trivial_prs"]:
        reasons.append("Notice: Repository restricts trivial/one-off PRs (limit open PRs).")
    if signals["pure_agent_prs_banned"]:
        reasons.append(
            "Notice: Repository bans pure-agent PRs; a human must understand, review and test "
            "every changed line."
        )
    if signals["pr_checklist_required"]:
        reasons.append("Notice: Agents must run the repository's pr-checklist skill before opening a PR.")
    if pr_scan_truncated:
        reasons.append(
            f"Notice: File-overlap check read only the {pr_scan_limit} newest open PRs; "
            "raise --pr-scan-limit or search the rest by hand."
        )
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
            "state": issue_state,
            "labels": resolved_labels,
            "assignees": issue_assignees,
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
            "file_scan_truncated": pr_scan_truncated,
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
        "--pr-scan-limit",
        type=positive_int,
        default=DEFAULT_PR_SCAN_LIMIT,
        help=f"Newest open PRs to read for --target-file overlap (default: {DEFAULT_PR_SCAN_LIMIT}).",
    )
    p.add_argument(
        "--issue-label",
        action="append",
        default=[],
        dest="issue_labels",
        help="Optional issue label override (repeatable; useful with --skip-gh).",
    )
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


def positive_int(value: str) -> int:
    number = int(value)
    if number < 1:
        raise argparse.ArgumentTypeError("must be >= 1")
    return number


def main(argv: Sequence[str] | None = None) -> int:
    use_utf8_output()
    args = build_parser().parse_args(argv)
    try:
        payload = preflight_policy(
            state_dir=args.state_dir,
            repo_slug=args.repo,
            issue_number=args.issue,
            issue_title=args.title,
            issue_labels=args.issue_labels,
            target_files=args.target_files,
            skip_gh=args.skip_gh,
            pr_scan_limit=args.pr_scan_limit,
        )
    except (PipelineError, ValueError, OSError) as exc:
        print(f"[stage 3: preflight] ERROR: {exc}", file=sys.stderr)
        return 1
    print(
        f"[stage 3: preflight] {payload['repo']}#{payload['issue']['number']} "
        f"-> verdict={payload['verdict']} -> {args.state_dir / 'preflight.json'}"
    )
    for reason in payload["reasons"]:
        print(f"  - {reason}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
