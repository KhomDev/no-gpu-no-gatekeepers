"""Unified CLI entry point for the 6-stage No GPU, No Gatekeepers pipeline.

Subcommands:
  sync       Stage 1: Inspect local clones & CPU toolchains -> repos.json
  mine       Stage 2: Mine & rank CPU issues by merge likelihood -> candidates.json
  preflight  Stage 3: Check CONTRIBUTING/PR template/competing PRs -> preflight.json
  scaffold   Stage 4: Create sanitized branch + isolated git worktree -> session.json
  verify     Stage 5: Enforce committed diff guardrails, DCO, leak scan & CPU tests -> verification.json
  bundle     Stage 6: Re-verify commit, render pr_body.md & print safe fork push/PR commands
  scout      Lane 1 shortcut: chain sync -> mine -> preflight for top N candidates,
             clearing stale preflight.json first and selecting the highest-ranked GO
             candidate into preflight.json
"""

from __future__ import annotations

import argparse
import importlib
import shutil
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
    run_cmd,
    sanitize_slug,
    use_utf8_output,
    write_json_atomic,
)

stage01 = importlib.import_module("01_sync_repos")
stage02 = importlib.import_module("02_mine_cpu_issues")
stage03 = importlib.import_module("03_preflight_policy")
stage04 = importlib.import_module("04_scaffold_worktree")
stage05 = importlib.import_module("05_verify_patch")
stage06 = importlib.import_module("06_render_pr_bundle")


MAX_CHECKS_PER_GO = 4


def run_scout(
    manifest: Path,
    repos_root: Path,
    state_dir: Path,
    pull: bool = False,
    limit: int = 20,
    max_per_repo: int = 1,
    top: int = 3,
    repos_filter: Sequence[str] | None = None,
    runner: CommandRunner = run_cmd,
) -> dict[str, Any]:
    """Chain Stage 1 (sync) -> Stage 2 (mine) -> Stage 3 (preflight) for top N candidates.

    Walks down the ranking until `top` candidates are GO (or MAX_CHECKS_PER_GO * top have
    been checked), then numbers the results GO-first so #1 is always the promoted pick.

    Clears any stale preflight.json and scout_summary.json before starting so an old GO can
    never survive an empty or failing run, including through scaffold --candidate.

    Writes each candidate's preflight to .ngng-state/preflight_<slug>_<issue>.json, writes
    .ngng-state/scout_summary.json,
    and promotes ONLY the highest-ranked GO candidate to .ngng-state/preflight.json
    (or the #1 non-GO candidate if none are GO so scaffold safely refuses).
    """
    ensure_state_dir(state_dir)
    for stale_name in ("preflight.json", "scout_summary.json"):
        (state_dir / stale_name).unlink(missing_ok=True)

    if runner is run_cmd and shutil.which("gh") is None:
        raise PipelineError(
            "GitHub CLI ('gh') not found on PATH; install/authenticate gh before running scout."
        )

    repos_payload = stage01.sync_repos(
        manifest_path=manifest,
        repos_root=repos_root,
        state_dir=state_dir,
        pull=pull,
        runner=runner,
    )
    candidates_payload = stage02.mine_cpu_issues(
        state_dir=state_dir,
        limit_per_repo=limit,
        max_per_repo=max_per_repo,
        repos_filter=repos_filter,
        runner=runner,
    )

    if candidates_payload["errors"] and not candidates_payload["candidates"]:
        first_err = candidates_payload["errors"][0]
        raise PipelineError(
            f"Mining failed for {len(candidates_payload['errors'])} repo(s) "
            f"(first error on {first_err.get('repo')}: {first_err.get('error')})."
        )

    policy_cache: dict[str, Any] = {}

    def check(cand: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
        safe_repo = sanitize_slug(str(cand["repo"]).replace("/", "-"), max_len=40)
        issue_num = int(cand["number"])
        per_cand_path = state_dir / f"preflight_{safe_repo}_{issue_num}.json"
        pf = stage03.preflight_policy(
            state_dir=state_dir,
            repo_slug=cand["repo"],
            issue_number=issue_num,
            issue_title=str(cand["title"]),
            issue_labels=cand.get("labels") or (),
            output_path=per_cand_path,
            policy_cache=policy_cache,
            runner=runner,
        )
        record = {
            "repo": pf["repo"],
            "issue": pf["issue"]["number"],
            "title": pf["issue"]["title"],
            "score": cand["score"],
            "verdict": pf["verdict"],
            "reasons": pf["reasons"],
            "preflight_file": per_cand_path.name,
        }
        return pf, record

    queue = candidates_payload["candidates"][: max(0, top) * MAX_CHECKS_PER_GO]
    checked: list[tuple[dict[str, Any], dict[str, Any]]] = []
    with ThreadPoolExecutor(max_workers=MAX_PARALLEL) as pool:
        while len(checked) < len(queue):
            missing = top - sum(1 for pf, _ in checked if pf["verdict"] == "GO")
            if missing <= 0:
                break
            checked.extend(pool.map(check, queue[len(checked) : len(checked) + missing]))

    checked.sort(key=lambda item: item[0]["verdict"] != "GO")  # stable: keeps rank order
    preflight_records = [{"index": i, **rec} for i, (_, rec) in enumerate(checked, start=1)]

    selected: dict[str, Any] | None = checked[0][0] if checked else None
    if selected is not None:
        clean_selected = {
            k: v
            for k, v in selected.items()
            if k not in ("schema_version", "schema_type", "generated_at")
        }
        write_json_atomic(state_dir / "preflight.json", clean_selected, schema_type="preflight")

    summary_payload: dict[str, Any] = {
        "repos_count": len(repos_payload["repos"]),
        "candidate_count": len(candidates_payload["candidates"]),
        "selected": (
            {
                "repo": selected["repo"],
                "issue": selected["issue"]["number"],
                "verdict": selected["verdict"],
            }
            if selected
            else None
        ),
        "preflight_results": preflight_records,
    }
    write_json_atomic(state_dir / "scout_summary.json", summary_payload, schema_type="scout_summary")
    return summary_payload


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="ngng.py",
        description="No GPU, No Gatekeepers — 6-stage CPU-only open-source contributor pipeline.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p1 = sub.add_parser("sync", help="Stage 1: Inspect local clones and toolchains.")
    stage01.build_parser(p1)

    p2 = sub.add_parser("mine", help="Stage 2: Mine and rank CPU issues by merge likelihood.")
    stage02.build_parser(p2)

    p3 = sub.add_parser("preflight", help="Stage 3: Check repo policy and competing PRs.")
    stage03.build_parser(p3)

    p4 = sub.add_parser("scaffold", help="Stage 4: Create isolated git worktree.")
    stage04.build_parser(p4)

    p5 = sub.add_parser("verify", help="Stage 5: Verify committed diff, DCO, leaks, and CPU tests.")
    stage05.build_parser(p5)

    p6 = sub.add_parser("bundle", help="Stage 6: Re-verify commit, render pr_body.md & safe commands.")
    stage06.build_parser(p6)

    ps = sub.add_parser(
        "scout",
        help="Lane 1 shortcut: chain sync -> mine -> preflight for top N candidates.",
    )
    ps.add_argument("--manifest", type=Path, default=Path("repos.example.json"))
    ps.add_argument("--repos-root", type=Path, default=Path.cwd())
    ps.add_argument("--state-dir", type=Path, default=Path(DEFAULT_STATE_DIR))
    ps.add_argument("--pull", action="store_true")
    ps.add_argument("--limit", type=int, default=20)
    ps.add_argument("--max-per-repo", type=int, default=1)
    ps.add_argument("--top", type=int, default=3, help="GO candidates to look for (default: 3).")
    ps.add_argument("--repo", action="append", dest="repos")

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    use_utf8_output()
    parser = build_parser()
    args = parser.parse_args(argv)

    dispatch_stage = {
        "sync": stage01,
        "mine": stage02,
        "preflight": stage03,
        "scaffold": stage04,
        "verify": stage05,
        "bundle": stage06,
    }
    if args.command in dispatch_stage:
        sub_argv = list(argv[1:]) if argv is not None else sys.argv[2:]
        return int(dispatch_stage[args.command].main(sub_argv))

    if args.command == "scout":
        try:
            result = run_scout(
                manifest=args.manifest,
                repos_root=args.repos_root,
                state_dir=args.state_dir,
                pull=args.pull,
                limit=args.limit,
                max_per_repo=args.max_per_repo,
                top=args.top,
                repos_filter=args.repos,
            )
        except (PipelineError, ValueError, OSError) as exc:
            print(f"[scout] ERROR: {exc}", file=sys.stderr)
            return 1
        print(
            f"[scout] repos={result['repos_count']} "
            f"candidates={result['candidate_count']} "
            f"preflighted={len(result['preflight_results'])} "
            f"selected={result['selected']}"
        )
        for item in result["preflight_results"]:
            print(
                f"  #{item['index']} {item['repo']}#{item['issue']} "
                f"(score={item['score']}) -> {item['verdict']}: {item['title']}"
            )
            for reason in item["reasons"]:
                print(f"      {reason}")
        return 0

    parser.error(f"Unknown command: {args.command}")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
