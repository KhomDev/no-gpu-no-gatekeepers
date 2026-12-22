"""Stage 2: Mine open GitHub issues via gh, deterministically filter out
GPU-only, assigned, excluded-label, and competing-PR issues, and rank surviving
candidates by likelihood of merging (0-100 bounded additive score):

  1. No linked / competing open PR (hard filter + 25 base points)
  2. Outside PRs welcome policy (0-30 points)
  3. Reproducible on CPU & issue clarity (0-35 points)
  4. Bounded strategic tie-breaker (1-10 points, never crushes repos #9-#10)

By default caps surviving results at --max-per-repo 1 so --top 3 surfaces
distinct repositories rather than near-identical issues from a single repo.

Writes: <state_dir>/candidates.json (schema_type="candidates")
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections.abc import Sequence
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
    ensure_state_dir,
    read_json_state,
    run_cmd,
    use_utf8_output,
    validate_repo_slug,
    write_json_atomic,
)

GPU_KEYWORD_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = tuple(
    (label, re.compile(pattern, re.IGNORECASE))
    for label, pattern in (
        ("cuda", r"\bcuda\b"),
        ("cudnn", r"\bcudnn\b"),
        ("cublas", r"\bcublas\b"),
        ("cutlass", r"\bcutlass\b"),
        ("nccl", r"\bnccl\b"),
        ("nvlink", r"\bnvlink\b"),
        ("triton", r"\btriton\b"),
        ("flash-attn", r"\bflash[-_]?attn(?:ention)?\b"),
        ("bitsandbytes", r"\bbitsandbytes\b"),
        ("awq", r"\bawq\b"),
        ("gptq", r"\bgptq\b"),
        ("marlin", r"\bmarlin\b"),
        ("fp8", r"\bfp8\b"),
        ("nvfp4", r"\bnvfp4\b"),
        ("mxfp4", r"\bmxfp4\b"),
        ("rocm", r"\brocm\b"),
        ("hip", r"\bhip(?:cc)?\b"),
        ("nvcc", r"\bnvcc\b"),
        ("metal", r"\bmetal\b"),
        ("mps", r"\bmps\b"),
        ("vulkan", r"\bvulkan\b"),
        ("sycl", r"\bsycl\b"),
        ("cann", r"\bcann\b"),
        ("tensorrt", r"\btensorrt\b"),
        ("vram", r"\bvram\b"),
        ("h100", r"\bh100\b"),
        ("h200", r"\bh200\b"),
        ("a100", r"\ba100\b"),
        ("a10g", r"\ba10g\b"),
        ("l40", r"\bl40s?\b"),
        ("b200", r"\bb200\b"),
        ("rtx", r"\brtx\s*(?:30|40|50)\d{2}\b"),
        ("sm_arch", r"\bsm_?(?:80|86|89|90|100|120)\b"),
        ("blackwell", r"\bblackwell\b"),
        ("hopper", r"\bhopper\b"),
        ("ampere", r"\bampere\b"),
        ("multi-gpu", r"\bmulti[-\s]?gpu\b"),
        ("tensor parallel", r"\btensor\s+parallel\b"),
        ("tp=n", r"\btp\s*=\s*[2-9]\d*\b"),
        ("pipeline parallel", r"\bpipeline\s+parallel\b"),
        ("cuda oom", r"\bcuda\s+oom\b"),
        ("out of memory on gpu", r"\bout\s+of\s+memory\s+on\s+gpu\b"),
        ("gpu memory", r"\bgpu\s+memory\b"),
        ("device=cuda", r"device\s*=\s*['\"]?cuda"),
    )
)

# Phrases that mean "this reproduces without a GPU", wherever they appear.
CPU_EXPLICIT_OVERRIDE_RE = re.compile(
    r"\bcpu[- ](?:only|fallback|specific)\b|\bnon-gpu\b|\brunning\s+on\s+cpu\b|"
    r"\b(?:without|no)\s+cuda\b|\bwithout\s+(?:a\s+)?gpu\b|"
    # "no GPU memory left" is a GPU out-of-memory report, not a CPU-only one
    r"\bno\s+gpu\b(?!\s+(?:memory|mem|vram|ram|blocks?|cache|kv)\b)|"
    r"\bcuda\s+(?:is\s+)?not\s+available\b|"
    r"torch\.cuda\.is_available\(\)\s*==\s*false",
    re.IGNORECASE,
)
CPU_TITLE_TAG_RE = re.compile(r"\[cpu\]", re.IGNORECASE)

CPU_SIGNAL_KEYWORDS: tuple[str, ...] = (
    "gguf",
    "parser",
    "cli",
    "flag",
    "tokenizer",
    "chat template",
    "openai api",
    "http server",
    "json",
    "schema",
    "windows",
    "path",
    "config",
    "unit test",
    "documentation",
    "readme",
    "typo",
    "validation",
)

EXCLUDED_LABELS: frozenset[str] = frozenset(
    {
        "in-progress",
        "in progress",
        "wip",
        "wontfix",
        "won't fix",
        "duplicate",
        "invalid",
        "stale",
        "blocked",
        "needs-gpu",
        "gpu-only",
        "cuda",
    }
)

BUG_LABELS: frozenset[str] = frozenset({"bug", "defect", "regression"})
WELCOME_LABELS: frozenset[str] = frozenset(
    {
        "good first issue",
        "help wanted",
        "contributions-welcome",
        "ready-for-dev",
        "easy",
        "tests",
        "testing",
    }
)
OUTSIDE_POLICY_POINTS: dict[str, float] = {
    "open": 30.0,
    "restricted": 18.0,
    "maintainer_approval": 8.0,
}
FENCE_MARKER = "\x60\x60\x60"

_HTML_COMMENT_RE = re.compile(r"<!--.*?-->", re.DOTALL)
_BOILERPLATE_HEADING_RE = re.compile(
    r"^#{1,6}\s*(?:[^\w\n]*\s*)?"
    r"(?:your\s+current\s+environment|environment|system\s+info(?:rmation)?|"
    r"output\s+of\s+collect_env|before\s+submitting(?:\s+a\s+new\s+issue)?|"
    r"checklist|prerequisites)\b",
    re.IGNORECASE,
)
_ANY_HEADING_RE = re.compile(r"^#{1,6}\s+")
_CHECKLIST_LINE_RE = re.compile(r"^\s*[-*]\s*\[[ xX]\]\s+.*$")
_TEMPLATE_PROMPT_HEADING_RE = re.compile(
    r"^#{1,6}\s*(?:[^\w\n]*\s*)?(?:describe\s+the\s+bug|bug\s+description|"
    r"how\s+would\s+you\s+like\s+to\s+use\s+vllm|additional\s+context)\s*$",
    re.IGNORECASE,
)


def strip_issue_template_boilerplate(body: str) -> str:
    """Strip HTML comments, environment/checklist template sections, and checkbox items.

    Prevents issue-template boilerplate (e.g. 'Your current environment: GPU RTX 4090'
    or '- [x] I searched the documentation and config') from distorting GPU filtering
    or inflating CPU-signal scores.
    """
    if not body:
        return ""
    without_comments = _HTML_COMMENT_RE.sub("", body)
    kept_lines: list[str] = []
    skipping_section = False
    for line in without_comments.splitlines():
        if _ANY_HEADING_RE.match(line):
            if _BOILERPLATE_HEADING_RE.match(line):
                skipping_section = True
                continue
            skipping_section = False
            if _TEMPLATE_PROMPT_HEADING_RE.match(line):
                continue
        if skipping_section:
            continue
        if _CHECKLIST_LINE_RE.match(line):
            continue
        kept_lines.append(line)
    return "\n".join(kept_lines).strip()


def _extract_label_names(labels: Any) -> list[str]:
    if not isinstance(labels, list):
        return []
    names: list[str] = []
    for item in labels:
        if isinstance(item, str):
            names.append(item.strip().lower())
        elif isinstance(item, dict) and isinstance(item.get("name"), str):
            names.append(item["name"].strip().lower())
    return names


def classify_gpu_only(
    title: str,
    body: str,
    labels: Sequence[str],
) -> tuple[bool, list[str], list[str]]:
    """Deterministically classify whether an issue requires GPU hardware.

    Strips issue-template boilerplate (environment blocks, HTML comments, checklists)
    before scanning for GPU or CPU signals.

    Decision order: an explicit CPU marker ('[CPU]' title tag, 'cpu-only', 'without gpu')
    always keeps the issue; a GPU term in the title or labels, or two in the body, drops it;
    a single GPU term in passing is dropped only when fewer than two CPU signals back it up.
    """
    cleaned_body = strip_issue_template_boilerplate(body)
    haystack = f"{title}\n{cleaned_body}\n{' '.join(labels)}".lower()
    gpu_hits = [label for label, pat in GPU_KEYWORD_PATTERNS if pat.search(haystack)]
    cpu_hits = [kw for kw in CPU_SIGNAL_KEYWORDS if kw in haystack]
    explicit_cpu = CPU_TITLE_TAG_RE.search(title) or CPU_EXPLICIT_OVERRIDE_RE.search(haystack)
    if explicit_cpu:
        cpu_hits.insert(0, explicit_cpu.group(0).lower())
    if explicit_cpu or not gpu_hits:
        return False, gpu_hits, cpu_hits

    headline = f"{title}\n{' '.join(labels)}"
    in_headline = any(pat.search(headline) for _, pat in GPU_KEYWORD_PATTERNS)
    is_gpu = in_headline or len(gpu_hits) >= 2 or len(cpu_hits) < 2
    return is_gpu, gpu_hits, cpu_hits


def find_competing_prs(issue_number: int, open_prs: Sequence[dict[str, Any]]) -> list[int]:
    """Return sorted PR numbers that already reference issue_number."""
    pattern = re.compile(rf"(?<!\d)#{int(issue_number)}(?!\d)")
    competing: list[int] = []
    for pr in open_prs:
        if not isinstance(pr, dict):
            continue
        pr_num = pr.get("number")
        if not isinstance(pr_num, int):
            continue
        text = f"{pr.get('title') or ''}\n{pr.get('body') or ''}"
        if pattern.search(text):
            competing.append(pr_num)
    return sorted(set(competing))


def score_candidate_breakdown(
    repo_priority: int,
    issue: dict[str, Any],
    cpu_hits: Sequence[str],
    outside_prs_policy: str = "open",
    has_competing_pr: bool = False,
) -> dict[str, float]:
    """Compute a bounded (0-100) merge-likelihood score and its transparent breakdown.

    Factors:
    - no_competing_pr: 25 pts (0 total if a competing open PR exists)
    - outside_prs_welcome: 0-30 pts (open=30, restricted=18, maintainer_approval=8,
      boosted to 24 if explicitly labeled contributions-welcome/help wanted/ready-for-dev)
    - cpu_reproducibility: 0-35 pts (CPU signals, repro block/traceback, actionable labels)
    - strategic_tiebreaker: 1-10 pts (bounded so repos #9-#10 can beat lower-mergeability #1)
    """
    if has_competing_pr:
        return {
            "no_competing_pr": 0.0,
            "outside_prs_welcome": 0.0,
            "cpu_reproducibility": 0.0,
            "strategic_tiebreaker": 0.0,
            "total": 0.0,
        }

    labels = set(_extract_label_names(issue.get("labels", [])))
    body = strip_issue_template_boilerplate(str(issue.get("body") or ""))
    body_lower = body.lower()

    no_pr_pts = 25.0

    policy_norm = outside_prs_policy.strip().lower()
    outside_pts = OUTSIDE_POLICY_POINTS.get(policy_norm, 18.0)
    if policy_norm == "maintainer_approval" and (labels & WELCOME_LABELS):
        outside_pts = 24.0

    cpu_pts = 12.0
    cpu_pts += 3.0 * min(len(set(cpu_hits)), 4)
    if FENCE_MARKER in body or any(
        token in body_lower for token in ("traceback", "steps to reproduce", "expected", "actual")
    ):
        cpu_pts += 6.0
    label_bonus = 0.0
    if labels & BUG_LABELS:
        label_bonus += 3.0
    if labels & WELCOME_LABELS:
        label_bonus += 2.0
    cpu_pts += min(5.0, label_bonus)
    if len(body.strip()) < 40:
        cpu_pts -= 6.0

    comments = issue.get("comments")
    comment_count = len(comments) if isinstance(comments, list) else int(comments or 0)
    if comment_count > 15:
        cpu_pts -= 3.0
    cpu_pts = max(0.0, min(35.0, cpu_pts))

    tiebreaker = float(max(1, min(10, 11 - int(repo_priority))))
    total = round(max(0.0, min(100.0, no_pr_pts + outside_pts + cpu_pts + tiebreaker)), 2)

    return {
        "no_competing_pr": no_pr_pts,
        "outside_prs_welcome": outside_pts,
        "cpu_reproducibility": cpu_pts,
        "strategic_tiebreaker": tiebreaker,
        "total": total,
    }


def score_candidate(
    repo_priority: int,
    issue: dict[str, Any],
    cpu_hits: Sequence[str],
    outside_prs_policy: str = "open",
    has_competing_pr: bool = False,
) -> float:
    """Return the bounded 0-100 merge-likelihood score."""
    return score_candidate_breakdown(
        repo_priority=repo_priority,
        issue=issue,
        cpu_hits=cpu_hits,
        outside_prs_policy=outside_prs_policy,
        has_competing_pr=has_competing_pr,
    )["total"]


def _fetch_gh_json(
    argv: list[str],
    runner: CommandRunner,
) -> tuple[list[dict[str, Any]], str | None]:
    res = runner(argv, None, 45.0)
    if res.returncode != 0:
        return [], res.stderr.strip() or f"gh command exited with {res.returncode}"
    try:
        parsed = json.loads(res.stdout or "[]")
    except json.JSONDecodeError as exc:
        return [], f"Invalid JSON from gh: {exc}"
    if not isinstance(parsed, list):
        return [], "Expected JSON list from gh."
    return [item for item in parsed if isinstance(item, dict)], None


def mine_cpu_issues(
    state_dir: Path,
    limit_per_repo: int = 20,
    max_per_repo: int = 1,
    repos_filter: Sequence[str] | None = None,
    runner: CommandRunner = run_cmd,
) -> dict[str, Any]:
    """Run Stage 2 and write <state_dir>/candidates.json."""
    repos_state = read_json_state(
        state_dir / "repos.json",
        expected_schema_type="repos",
        required_keys=("repos",),
    )
    ensure_state_dir(state_dir)

    allowed = {validate_repo_slug(s) for s in repos_filter} if repos_filter else None
    candidates: list[dict[str, Any]] = []
    filtered_out: list[dict[str, Any]] = []
    errors: list[dict[str, str]] = []

    selected_repos = [
        (validate_repo_slug(repo["slug"]), repo)
        for repo in repos_state["repos"]
        if allowed is None or validate_repo_slug(repo["slug"]) in allowed
    ]

    def fetch_issues(slug: str) -> tuple[list[dict[str, Any]], str | None]:
        return _fetch_gh_json(
            [
                "gh",
                "issue",
                "list",
                "--repo",
                slug,
                "--state",
                "open",
                "--search",
                "is:open no:assignee -linked:pr",
                "--limit",
                str(limit_per_repo),
                "--json",
                "number,title,body,labels,assignees,createdAt,updatedAt,url,comments",
            ],
            runner=runner,
        )

    with ThreadPoolExecutor(max_workers=MAX_PARALLEL) as pool:
        fetched = list(pool.map(fetch_issues, [slug for slug, _ in selected_repos]))

    for (slug, repo), (issues, issue_err) in zip(selected_repos, fetched):
        priority = int(repo["priority"])
        outside_policy = str(repo.get("outside_prs_policy", "open"))
        if issue_err:
            errors.append({"repo": slug, "stage": "issues", "error": issue_err})
            continue

        for issue in issues:
            issue_num = issue.get("number")
            if not isinstance(issue_num, int):
                continue
            title = str(issue.get("title") or "").strip()
            body = str(issue.get("body") or "")
            labels = _extract_label_names(issue.get("labels", []))
            assignees = issue.get("assignees") or []

            if isinstance(assignees, list) and len(assignees) > 0:
                filtered_out.append(
                    {"repo": slug, "number": issue_num, "reason": "already_assigned"}
                )
                continue

            blocked_labels = sorted(set(labels) & EXCLUDED_LABELS)
            if blocked_labels:
                filtered_out.append(
                    {
                        "repo": slug,
                        "number": issue_num,
                        "reason": f"excluded_labels:{','.join(blocked_labels)}",
                    }
                )
                continue

            is_gpu, gpu_hits, cpu_hits = classify_gpu_only(title, body, labels)
            if is_gpu:
                filtered_out.append(
                    {
                        "repo": slug,
                        "number": issue_num,
                        "reason": f"gpu_only:{','.join(gpu_hits[:4])}",
                    }
                )
                continue

            breakdown = score_candidate_breakdown(
                repo_priority=priority,
                issue=issue,
                cpu_hits=cpu_hits,
                outside_prs_policy=outside_policy,
                has_competing_pr=False,
            )
            candidates.append(
                {
                    "repo": slug,
                    "repo_priority": priority,
                    "outside_prs_policy": outside_policy,
                    "ecosystem": repo.get("ecosystem", "mixed"),
                    "number": issue_num,
                    "title": title,
                    "url": str(issue.get("url") or f"https://github.com/{slug}/issues/{issue_num}"),
                    "labels": labels,
                    "cpu_signals": sorted(set(cpu_hits)),
                    "score": breakdown["total"],
                    "score_breakdown": breakdown,
                }
            )

    candidates.sort(
        key=lambda c: (-float(c["score"]), int(c["repo_priority"]), c["repo"], int(c["number"]))
    )

    if max_per_repo > 0:
        capped: list[dict[str, Any]] = []
        per_repo_counts: dict[str, int] = {}
        for cand in candidates:
            repo_key = str(cand["repo"])
            count = per_repo_counts.get(repo_key, 0)
            if count < max_per_repo:
                capped.append(cand)
                per_repo_counts[repo_key] = count + 1
            else:
                filtered_out.append(
                    {
                        "repo": repo_key,
                        "number": int(cand["number"]),
                        "reason": f"max_per_repo_cap:{max_per_repo}",
                    }
                )
        candidates = capped

    payload: dict[str, Any] = {
        "candidates": candidates,
        "filtered_out": filtered_out,
        "errors": errors,
        "max_per_repo": max_per_repo,
        "summary": {
            "candidate_count": len(candidates),
            "filtered_count": len(filtered_out),
            "error_count": len(errors),
        },
    }
    write_json_atomic(state_dir / "candidates.json", payload, schema_type="candidates")
    return payload


def build_parser(parser: argparse.ArgumentParser | None = None) -> argparse.ArgumentParser:
    p = parser or argparse.ArgumentParser(
        prog="02_mine_cpu_issues.py",
        description="Stage 2: Mine and rank CPU-verifiable issues by merge likelihood.",
    )
    p.add_argument(
        "--state-dir",
        type=Path,
        default=Path(DEFAULT_STATE_DIR),
        help=f"Pipeline state directory (default: {DEFAULT_STATE_DIR}).",
    )
    p.add_argument(
        "--limit",
        type=int,
        default=20,
        help="Max open issues to query per repo (default: 20).",
    )
    p.add_argument(
        "--max-per-repo",
        type=int,
        default=1,
        help="Max surviving candidates per repo (default: 1; pass 0 for unlimited).",
    )
    p.add_argument(
        "--repo",
        action="append",
        dest="repos",
        help="Optional owner/repo filter (repeatable).",
    )
    return p


def main(argv: Sequence[str] | None = None) -> int:
    use_utf8_output()
    args = build_parser().parse_args(argv)
    try:
        payload = mine_cpu_issues(
            state_dir=args.state_dir,
            limit_per_repo=args.limit,
            max_per_repo=args.max_per_repo,
            repos_filter=args.repos,
        )
    except (PipelineError, ValueError, OSError) as exc:
        print(f"[stage 2: mine] ERROR: {exc}", file=sys.stderr)
        return 1
    s = payload["summary"]
    print(
        f"[stage 2: mine] {s['candidate_count']} CPU candidates, "
        f"{s['filtered_count']} filtered out, {s['error_count']} errors "
        f"-> {args.state_dir / 'candidates.json'}"
    )
    for err in payload["errors"]:
        print(f"[stage 2: mine] WARNING: {err['repo']}: {err['error']}", file=sys.stderr)
    # Partial results are usable; every queried repo failing is not.
    return 1 if payload["errors"] and not payload["candidates"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
