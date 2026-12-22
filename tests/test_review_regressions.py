"""Red-first regression tests for every review finding.

Covers:
- Must-Fix #1-#7 (PS 5.1 double-quote arg injection, upstream alias fork bypass,
  broken gh repo fork command, --target-file overlap, cross-repo state mixing,
  stale GO surviving empty scout, worktree base ref safety)
- New Contradictions #8-#10 (transformers contributions-welcome, OpenHands
  Dependabot false-positive + ready-for-dev, scaffold --candidate N)
- Not Touched #11-#14 (leak scanner hf_/MSYS/escaped Windows + allow deletions,
  GPU filter env stripping & kernel catches, clean CLI errors & nonzero scout
  on missing gh, full sabotage/mutation gate coverage)
- Ranking #15-#16 (strip template boilerplate before scoring, max 1 per repo)
- TestLatestReview: [CPU] issues kept, stale scout_summary, failed issue lookup, upstream
  fetch, upstream push refusal, scout filling its GO list, leak/DCO edge cases, AI-policy
  notices, and the five gates earlier suites did not cover
"""

from __future__ import annotations

import importlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parents[1] / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import _common as common
import ngng

stage01 = importlib.import_module("01_sync_repos")
stage02 = importlib.import_module("02_mine_cpu_issues")
stage03 = importlib.import_module("03_preflight_policy")
stage04 = importlib.import_module("04_scaffold_worktree")
stage05 = importlib.import_module("05_verify_patch")
stage06 = importlib.import_module("06_render_pr_bundle")


def _git(cwd: Path, *args: str) -> str:
    res = common.run_cmd(["git", *args], cwd=cwd, timeout=30.0)
    if res.returncode != 0:
        raise AssertionError(f"git {' '.join(args)} failed: {res.stderr or res.stdout}")
    return res.stdout.strip()


def _init_clone_with_bare(
    tmp: Path,
    name: str,
    origin_url: str | None = None,
    fork_url: str | None = None,
    initial_files: dict[str, str] | None = None,
    default_branch: str = "main",
) -> tuple[Path, Path]:
    bare = tmp / f"{name}.git"
    bare.mkdir(parents=True, exist_ok=True)
    _git(bare, "init", "--bare", "-b", default_branch)

    clone = tmp / name
    _git(tmp, "clone", str(bare), str(clone))
    _git(clone, "config", "user.name", "Test Contributor")
    _git(clone, "config", "user.email", "test@example.com")

    files = initial_files or {"app.py": "def run():\n    return 1\n"}
    for rel, content in files.items():
        p = clone / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content, encoding="utf-8")
    _git(clone, "add", ".")
    _git(clone, "commit", "-m", "initial commit")
    _git(clone, "push", "-u", "origin", default_branch)

    if origin_url is not None:
        _git(clone, "remote", "set-url", "origin", origin_url)
    if fork_url is not None:
        _git(clone, "remote", "add", "fork", fork_url)
    return bare, clone


def _write_manifest(path: Path, entries: list[dict]) -> Path:
    path.write_text(
        json.dumps({"schema_version": "1.0", "repos": entries}, indent=2),
        encoding="utf-8",
    )
    return path


class TestReviewRegressions(unittest.TestCase):
    """Strict red-first regression suite for all 16 review items."""

    # ------------------------------------------------------------------
    # Must-Fix #1: PowerShell 5.1 double-quote argument injection
    # ------------------------------------------------------------------
    def test_01_powershell_51_double_quote_argument_injection_blocked(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            _, _clone = _init_clone_with_bare(
                tmp,
                "demo",
                origin_url="https://github.com/upstream-org/demo.git",
                fork_url="https://github.com/octocat/demo.git",
            )
            state_dir = tmp / ".ngng-state"
            wt_root = tmp / "wts"
            manifest = _write_manifest(
                tmp / "repos.json",
                [
                    {
                        "slug": "upstream-org/demo",
                        "local_dir": "demo",
                        "priority": 1,
                        "default_branch": "main",
                        "ecosystem": "python",
                    }
                ],
            )
            stage01.sync_repos(manifest, tmp, state_dir)

            def fake_gh(argv, cwd, timeout):
                if argv[:2] == ["gh", "pr"]:
                    return common.CommandResult(list(argv), 0, "[]", "")
                if argv[:2] == ["gh", "issue"]:
                    return common.CommandResult(
                        list(argv),
                        0,
                        json.dumps({"state": "OPEN", "labels": [], "assignees": []}),
                        "",
                    )
                if argv[:3] == ["gh", "api", "user"]:
                    return common.CommandResult(list(argv), 0, "octocat\n", "")
                return common.run_cmd(argv, cwd, timeout)

            stage03.preflight_policy(
                state_dir,
                repo_slug="upstream-org/demo",
                issue_number=10,
                issue_title='Crash on "x --repo=evil/r flag',
                runner=fake_gh,
            )
            sess = stage04.scaffold_worktree(
                state_dir, fetch=False,
                worktree_root=wt_root,
                fork_remote="fork",
                fork_owner="octocat",
            )
            wt = Path(sess["worktree_path"])
            (wt / "app.py").write_text("def run():\n    return 2\n", encoding="utf-8")
            _git(wt, "add", "app.py")
            _git(wt, "commit", "-m", "fix: handle quote")

            ver = stage05.verify_patch(
                state_dir,
                commands=[f'"{sys.executable}" -c "print(123)"'],
            )
            self.assertTrue(ver["passed"], ver["failures"])

            bundle = stage06.render_pr_bundle(
                state_dir,
                title='Fix "x --repo=evil/r crash',
                fork_remote="fork",
                fork_owner="octocat",
                runner=fake_gh,
            )
            ps_pr = bundle["powershell_commands"]["pr_create"]
            m = re.search(r"--title\s+('(?:''|[^'])*')", ps_pr)
            self.assertIsNotNone(m, f"Could not find --title in {ps_pr}")
            quoted_title = m.group(1)
            self.assertNotIn('"', quoted_title, "Rendered PS --title must not contain double quotes")

            if os.name == "nt" and shutil.which("powershell.exe"):
                ps_cmd = (
                    f"& {common.quote_powershell(sys.executable)} -c "
                    f"'import json, sys; print(json.dumps(sys.argv[1:]))' "
                    f"--title {quoted_title}"
                )
                res = subprocess.run(
                    ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", ps_cmd],
                    check=False,
                    shell=False,
                    capture_output=True,
                    text=True,
                    timeout=30,
                )
                self.assertEqual(res.returncode, 0, res.stderr)
                argv_out = json.loads(res.stdout.strip())
                self.assertEqual(len(argv_out), 2, f"Argument injection split argv: {argv_out}")
                self.assertEqual(argv_out[0], "--title")
                self.assertNotIn("--repo=evil/r", argv_out)

    # ------------------------------------------------------------------
    # Must-Fix #2: Upstream alias (BrainBlend-AI/atomic-agents) not treated as fork
    # ------------------------------------------------------------------
    def test_02_upstream_alias_not_treated_as_fork_remote(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            _, clone = _init_clone_with_bare(
                tmp,
                "atomic-agents",
                origin_url="https://github.com/BrainBlend-AI/atomic-agents.git",
            )

            def fake_runner(argv, cwd, timeout):
                if argv[:3] == ["gh", "api", "user"]:
                    return common.CommandResult(list(argv), 0, "octocat\n", "")
                return common.run_cmd(argv, cwd, timeout)

            remotes = common.detect_fork_remote(
                clone,
                "Eigenwise/atomic-agents",
                runner=fake_runner,
            )
            self.assertIsNone(
                remotes["fork_remote"],
                f"Old upstream alias BrainBlend-AI was wrongly treated as fork: {remotes}",
            )
            self.assertIsNone(remotes["fork_owner"])

    # ------------------------------------------------------------------
    # Must-Fix #3: Suggested fork command must not use invalid gh repo fork <repo> --remote
    # ------------------------------------------------------------------
    def test_03_missing_fork_setup_command_is_valid_gh_syntax(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            _, _clone = _init_clone_with_bare(
                tmp,
                "demo",
                origin_url="https://github.com/upstream-org/demo.git",
            )
            state_dir = tmp / ".ngng-state"
            wt_root = tmp / "wts"
            manifest = _write_manifest(
                tmp / "repos.json",
                [
                    {
                        "slug": "upstream-org/demo",
                        "local_dir": "demo",
                        "priority": 1,
                        "default_branch": "main",
                        "ecosystem": "python",
                    }
                ],
            )
            stage01.sync_repos(manifest, tmp, state_dir)

            def fake_gh(argv, cwd, timeout):
                if argv[:2] == ["gh", "pr"]:
                    return common.CommandResult(list(argv), 0, "[]", "")
                if argv[:2] == ["gh", "issue"]:
                    return common.CommandResult(
                        list(argv),
                        0,
                        json.dumps({"state": "OPEN", "labels": [], "assignees": []}),
                        "",
                    )
                if argv[:3] == ["gh", "api", "user"]:
                    return common.CommandResult(list(argv), 0, "octocat\n", "")
                return common.run_cmd(argv, cwd, timeout)

            stage03.preflight_policy(
                state_dir,
                repo_slug="upstream-org/demo",
                issue_number=11,
                issue_title="No fork test",
                runner=fake_gh,
            )
            sess = stage04.scaffold_worktree(state_dir, worktree_root=wt_root, fetch=False)
            wt = Path(sess["worktree_path"])
            (wt / "app.py").write_text("def run():\n    return 2\n", encoding="utf-8")
            _git(wt, "add", "app.py")
            _git(wt, "commit", "-m", "fix: small")
            ver = stage05.verify_patch(
                state_dir,
                commands=[f'"{sys.executable}" -c "print(1)"'],
            )
            self.assertTrue(ver["passed"], ver["failures"])

            bundle = stage06.render_pr_bundle(state_dir, runner=fake_gh)
            self.assertTrue(bundle["fork_missing"])
            for cmd in (bundle["fork_setup_posix"], bundle["fork_setup_powershell"]):
                self.assertNotIn("upstream-org/demo", cmd, f"Invalid gh repo fork <repo> --remote: {cmd}")
                self.assertIn("gh repo fork --remote", cmd)

    # ------------------------------------------------------------------
    # Must-Fix #4: --target-file detects open PR not mentioning the issue number
    # ------------------------------------------------------------------
    def test_04_preflight_target_file_detects_pr_not_mentioning_issue(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            _, _clone = _init_clone_with_bare(
                tmp,
                "demo",
                origin_url="https://github.com/upstream-org/demo.git",
            )
            state_dir = tmp / ".ngng-state"
            manifest = _write_manifest(
                tmp / "repos.json",
                [
                    {
                        "slug": "upstream-org/demo",
                        "local_dir": "demo",
                        "priority": 1,
                        "default_branch": "main",
                        "ecosystem": "python",
                    }
                ],
            )
            stage01.sync_repos(manifest, tmp, state_dir)

            def fake_gh(argv, cwd, timeout):
                if argv[:3] == ["gh", "issue", "view"]:
                    return common.CommandResult(
                        list(argv),
                        0,
                        json.dumps({"state": "OPEN", "labels": [], "assignees": []}),
                        "",
                    )
                if argv[:3] == ["gh", "pr", "list"]:
                    if "--search" in argv:
                        # PR #99 does NOT mention issue #42
                        return common.CommandResult(list(argv), 0, "[]", "")
                    # Unfiltered open PR list includes PR #99 editing pkg/foo.py
                    return common.CommandResult(
                        list(argv),
                        0,
                        json.dumps(
                            [
                                {
                                    "number": 99,
                                    "title": "Refactor foo",
                                    "body": "Cleanup without issue link",
                                    "url": "https://github.com/upstream-org/demo/pull/99",
                                    "files": [{"path": "pkg/foo.py"}],
                                }
                            ]
                        ),
                        "",
                    )
                return common.run_cmd(argv, cwd, timeout)

            pf = stage03.preflight_policy(
                state_dir,
                repo_slug="upstream-org/demo",
                issue_number=42,
                issue_title="Fix foo edge case",
                target_files=["pkg/foo.py"],
                runner=fake_gh,
            )
            self.assertEqual(pf["verdict"], "SKIP", f"Expected SKIP on file overlap, got {pf}")
            overlap_prs = [item["pr_number"] for item in pf["competing_prs"]["file_overlaps"]]
            self.assertIn(99, overlap_prs)

    # ------------------------------------------------------------------
    # Must-Fix #5: Cross-repo preflight overwrite cannot bypass DCO
    # ------------------------------------------------------------------
    def test_05_cross_repo_preflight_overwrite_cannot_bypass_dco(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            _, _repo_a = _init_clone_with_bare(
                tmp,
                "repo-a",
                origin_url="https://github.com/org-a/repo-a.git",
                fork_url="https://github.com/octocat/repo-a.git",
                initial_files={
                    "CONTRIBUTING.md": "All commits require Developer Certificate of Origin (Signed-off-by).",
                    "app.py": "x = 1\n",
                },
            )
            _, _repo_b = _init_clone_with_bare(
                tmp,
                "repo-b",
                origin_url="https://github.com/org-b/repo-b.git",
                fork_url="https://github.com/octocat/repo-b.git",
                initial_files={"README.md": "Welcome!"},
            )
            state_dir = tmp / ".ngng-state"
            wt_root = tmp / "wts"
            manifest = _write_manifest(
                tmp / "repos.json",
                [
                    {
                        "slug": "org-a/repo-a",
                        "local_dir": "repo-a",
                        "priority": 1,
                        "default_branch": "main",
                        "ecosystem": "python",
                        "dco_required": True,
                    },
                    {
                        "slug": "org-b/repo-b",
                        "local_dir": "repo-b",
                        "priority": 2,
                        "default_branch": "main",
                        "ecosystem": "python",
                        "dco_required": False,
                    },
                ],
            )
            stage01.sync_repos(manifest, tmp, state_dir)

            def fake_gh(argv, cwd, timeout):
                if argv[:2] == ["gh", "pr"]:
                    return common.CommandResult(list(argv), 0, "[]", "")
                if argv[:2] == ["gh", "issue"]:
                    return common.CommandResult(
                        list(argv),
                        0,
                        json.dumps({"state": "OPEN", "labels": [], "assignees": []}),
                        "",
                    )
                if argv[:3] == ["gh", "api", "user"]:
                    return common.CommandResult(list(argv), 0, "octocat\n", "")
                return common.run_cmd(argv, cwd, timeout)

            stage03.preflight_policy(
                state_dir,
                repo_slug="org-a/repo-a",
                issue_number=1,
                issue_title="DCO bug",
                runner=fake_gh,
            )
            sess = stage04.scaffold_worktree(
                state_dir, fetch=False,
                worktree_root=wt_root,
                fork_remote="fork",
                fork_owner="octocat",
            )
            wt = Path(sess["worktree_path"])
            (wt / "app.py").write_text("x = 2\n", encoding="utf-8")
            _git(wt, "add", "app.py")
            # Unsigned commit (no -s / Signed-off-by)
            _git(wt, "commit", "-m", "fix: unsigned commit")

            # Overwrite preflight.json with repo-b (no DCO)
            stage03.preflight_policy(
                state_dir,
                repo_slug="org-b/repo-b",
                issue_number=99,
                issue_title="Other repo",
                runner=fake_gh,
            )

            ver = stage05.verify_patch(
                state_dir,
                commands=[f'"{sys.executable}" -c "print(1)"'],
            )
            self.assertFalse(
                ver["passed"],
                "Unsigned commit on DCO repo passed verify after preflight.json was overwritten by another repo!",
            )
            with self.assertRaises(common.PolicyGateError):
                stage06.render_pr_bundle(state_dir, runner=fake_gh)

    # ------------------------------------------------------------------
    # Must-Fix #6: Stale GO preflight.json must not survive empty scout
    # ------------------------------------------------------------------
    def test_06_scout_clears_stale_go_preflight_when_no_candidates(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            _, _clone = _init_clone_with_bare(
                tmp,
                "demo",
                origin_url="https://github.com/upstream-org/demo.git",
            )
            state_dir = tmp / ".ngng-state"
            wt_root = tmp / "wts"
            manifest = _write_manifest(
                tmp / "repos.json",
                [
                    {
                        "slug": "upstream-org/demo",
                        "local_dir": "demo",
                        "priority": 1,
                        "default_branch": "main",
                        "ecosystem": "python",
                    }
                ],
            )
            stage01.sync_repos(manifest, tmp, state_dir)

            # Seed an old GO preflight.json
            common.write_json_atomic(
                state_dir / "preflight.json",
                {
                    "verdict": "GO",
                    "reasons": ["Old stale GO"],
                    "repo": "upstream-org/demo",
                    "gh_checked": True,
                    "gh_error": None,
                    "issue": {"number": 7, "title": "Old issue", "url": "https://example.com/7"},
                    "policy": {"target_branch": "main", "dco_required": False},
                    "competing_prs": {"direct_issue_refs": [], "file_overlaps": []},
                    "maintainer_comment_draft": None,
                },
                schema_type="preflight",
            )

            def empty_gh(argv, cwd, timeout):
                if argv[:2] == ["gh", "issue"]:
                    return common.CommandResult(list(argv), 0, "[]", "")
                return common.run_cmd(argv, cwd, timeout)

            ngng.run_scout(manifest, tmp, state_dir, top=3, runner=empty_gh)

            pf_path = state_dir / "preflight.json"
            if pf_path.exists():
                pf = common.read_json_state(pf_path, expected_schema_type="preflight")
                self.assertNotEqual(pf["verdict"], "GO", "Stale GO survived empty scout!")
            with self.assertRaises((common.StateError, common.PolicyGateError)):
                stage04.scaffold_worktree(state_dir, worktree_root=wt_root, fetch=False)

    # ------------------------------------------------------------------
    # Must-Fix #7: Worktrees must start from upstream target branch, never HEAD or stale local
    # ------------------------------------------------------------------
    def test_07a_scaffold_uses_origin_target_branch_not_current_fix_branch(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            _bare, clone = _init_clone_with_bare(tmp, "webui", default_branch="main")
            # Create dev on origin, remove local dev, checkout fix/leaked with extra commit
            _git(clone, "checkout", "-b", "dev")
            (clone / "dev.txt").write_text("dev base\n", encoding="utf-8")
            _git(clone, "add", "dev.txt")
            _git(clone, "commit", "-m", "dev commit")
            _git(clone, "push", "-u", "origin", "dev")
            origin_dev_sha = _git(clone, "rev-parse", "origin/dev")

            _git(clone, "checkout", "-b", "fix/leaked")
            (clone / "leak.txt").write_text("leaked commit\n", encoding="utf-8")
            _git(clone, "add", "leak.txt")
            _git(clone, "commit", "-m", "leaked work")
            _git(clone, "branch", "-D", "dev")

            state_dir = tmp / ".ngng-state"
            wt_root = tmp / "wts"
            manifest = _write_manifest(
                tmp / "repos.json",
                [
                    {
                        "slug": "open-webui/open-webui",
                        "local_dir": "webui",
                        "priority": 1,
                        "default_branch": "dev",
                        "ecosystem": "mixed",
                    }
                ],
            )
            stage01.sync_repos(manifest, tmp, state_dir)
            common.write_json_atomic(
                state_dir / "preflight.json",
                {
                    "verdict": "GO",
                    "reasons": ["ok"],
                    "repo": "open-webui/open-webui",
                    "gh_checked": True,
                    "gh_error": None,
                    "issue": {"number": 55, "title": "Fix dev", "url": "https://example.com/55"},
                    "policy": {"target_branch": "dev", "dco_required": False},
                    "competing_prs": {"direct_issue_refs": [], "file_overlaps": []},
                    "maintainer_comment_draft": None,
                },
                schema_type="preflight",
            )
            sess = stage04.scaffold_worktree(state_dir, worktree_root=wt_root, fetch=False)
            self.assertEqual(
                sess["base_sha"],
                origin_dev_sha,
                f"Worktree leaked fix/leaked HEAD instead of starting from origin/dev! {sess}",
            )
            self.assertFalse((Path(sess["worktree_path"]) / "leak.txt").exists())

    def test_07b_scaffold_fails_hard_when_target_branch_missing_locally_and_remotely(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            _, clone = _init_clone_with_bare(tmp, "webui", default_branch="main")
            _git(clone, "checkout", "-b", "fix/leaked")
            (clone / "leak.txt").write_text("leaked\n", encoding="utf-8")
            _git(clone, "add", "leak.txt")
            _git(clone, "commit", "-m", "leaked")

            state_dir = tmp / ".ngng-state"
            wt_root = tmp / "wts"
            manifest = _write_manifest(
                tmp / "repos.json",
                [
                    {
                        "slug": "open-webui/open-webui",
                        "local_dir": "webui",
                        "priority": 1,
                        "default_branch": "dev",
                        "ecosystem": "mixed",
                    }
                ],
            )
            stage01.sync_repos(manifest, tmp, state_dir)
            common.write_json_atomic(
                state_dir / "preflight.json",
                {
                    "verdict": "GO",
                    "reasons": ["ok"],
                    "repo": "open-webui/open-webui",
                    "gh_checked": True,
                    "gh_error": None,
                    "issue": {"number": 56, "title": "Missing dev", "url": "https://example.com/56"},
                    "policy": {"target_branch": "dev", "dco_required": False},
                    "competing_prs": {"direct_issue_refs": [], "file_overlaps": []},
                    "maintainer_comment_draft": None,
                },
                schema_type="preflight",
            )
            with self.assertRaises(common.StateError):
                stage04.scaffold_worktree(state_dir, worktree_root=wt_root, fetch=False)

    def test_07c_scaffold_prefers_fresher_origin_main_over_stale_local_main(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            bare, clone = _init_clone_with_bare(tmp, "demo", default_branch="main")
            # Push a newer commit from a second clone, then fetch in first clone without pulling
            clone2 = tmp / "demo2"
            _git(tmp, "clone", str(bare), str(clone2))
            _git(clone2, "config", "user.name", "Upstream")
            _git(clone2, "config", "user.email", "up@example.com")
            (clone2 / "newer.txt").write_text("newer upstream commit\n", encoding="utf-8")
            _git(clone2, "add", "newer.txt")
            _git(clone2, "commit", "-m", "upstream advance")
            _git(clone2, "push", "origin", "main")

            _git(clone, "fetch", "origin")
            origin_main_sha = _git(clone, "rev-parse", "origin/main")
            local_main_sha = _git(clone, "rev-parse", "main")
            self.assertNotEqual(origin_main_sha, local_main_sha)

            state_dir = tmp / ".ngng-state"
            wt_root = tmp / "wts"
            manifest = _write_manifest(
                tmp / "repos.json",
                [
                    {
                        "slug": "upstream-org/demo",
                        "local_dir": "demo",
                        "priority": 1,
                        "default_branch": "main",
                        "ecosystem": "python",
                    }
                ],
            )
            stage01.sync_repos(manifest, tmp, state_dir)
            common.write_json_atomic(
                state_dir / "preflight.json",
                {
                    "verdict": "GO",
                    "reasons": ["ok"],
                    "repo": "upstream-org/demo",
                    "gh_checked": True,
                    "gh_error": None,
                    "issue": {"number": 57, "title": "Fresh base", "url": "https://example.com/57"},
                    "policy": {"target_branch": "main", "dco_required": False},
                    "competing_prs": {"direct_issue_refs": [], "file_overlaps": []},
                    "maintainer_comment_draft": None,
                },
                schema_type="preflight",
            )
            sess = stage04.scaffold_worktree(state_dir, worktree_root=wt_root, fetch=False)
            self.assertEqual(
                sess["base_sha"],
                origin_main_sha,
                "Worktree started from stale local main instead of fresher origin/main!",
            )

    # ------------------------------------------------------------------
    # New Contradiction #8: transformers contributions-welcome label -> GO
    # ------------------------------------------------------------------
    def test_08_transformers_contributions_welcome_label_allows_go(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            _, _clone = _init_clone_with_bare(
                tmp,
                "transformers",
                origin_url="https://github.com/huggingface/transformers.git",
                initial_files={
                    "CONTRIBUTING.md": (
                        "Please **DO NOT**:\n"
                        "- Open PRs for issues where the author or a maintainer has not asked "
                        "for contributions, or added the `contributions-welcome` tag.\n"
                        "Please **DO**:\n"
                        "- Contribute to issues marked `contributions-welcome`, if another user "
                        "hasn't opened a PR already.\n"
                    ),
                },
            )
            state_dir = tmp / ".ngng-state"
            manifest = _write_manifest(
                tmp / "repos.json",
                [
                    {
                        "slug": "huggingface/transformers",
                        "local_dir": "transformers",
                        "priority": 3,
                        "default_branch": "main",
                        "ecosystem": "python",
                        "outside_prs_policy": "maintainer_approval",
                    }
                ],
            )
            stage01.sync_repos(manifest, tmp, state_dir)

            def gh_with_label(label_list):
                def _runner(argv, cwd, timeout):
                    if argv[:3] == ["gh", "issue", "view"]:
                        return common.CommandResult(
                            list(argv),
                            0,
                            json.dumps(
                                {
                                    "state": "OPEN",
                                    "labels": [{"name": lbl} for lbl in label_list],
                                    "assignees": [],
                                }
                            ),
                            "",
                        )
                    if argv[:2] == ["gh", "pr"]:
                        return common.CommandResult(list(argv), 0, "[]", "")
                    return common.run_cmd(argv, cwd, timeout)
                return _runner

            pf_go = stage03.preflight_policy(
                state_dir,
                repo_slug="huggingface/transformers",
                issue_number=101,
                issue_title="Welcome issue",
                runner=gh_with_label(["contributions-welcome", "bug"]),
            )
            self.assertEqual(
                pf_go["verdict"],
                "GO",
                f"transformers issue with contributions-welcome should be GO, got {pf_go['verdict']}",
            )

            pf_cf = stage03.preflight_policy(
                state_dir,
                repo_slug="huggingface/transformers",
                issue_number=102,
                issue_title="Unlabeled issue",
                runner=gh_with_label(["bug"]),
            )
            self.assertEqual(pf_cf["verdict"], "COMMENT_FIRST")

    # ------------------------------------------------------------------
    # New Contradiction #9: OpenHands Dependabot sentence not false positive + ready-for-dev enforced
    # ------------------------------------------------------------------
    def test_09_openhands_dependabot_not_false_positive_and_ready_for_dev_enforced(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            _, _clone = _init_clone_with_bare(
                tmp,
                "OpenHands",
                origin_url="https://github.com/OpenHands/OpenHands.git",
                initial_files={
                    "AGENTS.md": (
                        "## Dependency release-age policy\n"
                        "- Security updates can bypass Dependabot cooldown. An urgent exception "
                        "needs explicit maintainer approval recorded in the PR with the package, "
                        "version, advisory/reason, and publication time.\n"
                    ),
                    ".github/pull_request_template.md": (
                        "HUMAN:\n\n---\n\nAGENT:\n\n## Issue Number\n"
                        "<!-- Required. The linked issue must carry the `ready-for-dev` label, "
                        "which means it has clear acceptance criteria. -->\nFixes #\n"
                    ),
                },
            )
            state_dir = tmp / ".ngng-state"
            manifest = _write_manifest(
                tmp / "repos.json",
                [
                    {
                        "slug": "OpenHands/OpenHands",
                        "local_dir": "OpenHands",
                        "priority": 8,
                        "default_branch": "main",
                        "ecosystem": "mixed",
                        "outside_prs_policy": "open",
                    }
                ],
            )
            stage01.sync_repos(manifest, tmp, state_dir)

            def gh_with_label(label_list):
                def _runner(argv, cwd, timeout):
                    if argv[:3] == ["gh", "issue", "view"]:
                        return common.CommandResult(
                            list(argv),
                            0,
                            json.dumps(
                                {
                                    "state": "OPEN",
                                    "labels": [{"name": lbl} for lbl in label_list],
                                    "assignees": [],
                                }
                            ),
                            "",
                        )
                    if argv[:2] == ["gh", "pr"]:
                        return common.CommandResult(list(argv), 0, "[]", "")
                    return common.run_cmd(argv, cwd, timeout)
                return _runner

            pf_go = stage03.preflight_policy(
                state_dir,
                repo_slug="OpenHands/OpenHands",
                issue_number=201,
                issue_title="Ready issue",
                runner=gh_with_label(["ready-for-dev", "bug"]),
            )
            self.assertEqual(
                pf_go["verdict"],
                "GO",
                f"OpenHands issue WITH ready-for-dev should be GO, got {pf_go['verdict']}: {pf_go['reasons']}",
            )

            pf_cf = stage03.preflight_policy(
                state_dir,
                repo_slug="OpenHands/OpenHands",
                issue_number=202,
                issue_title="Not ready issue",
                runner=gh_with_label(["bug"]),
            )
            self.assertEqual(
                pf_cf["verdict"],
                "COMMENT_FIRST",
                f"OpenHands issue WITHOUT ready-for-dev should be COMMENT_FIRST, got {pf_cf['verdict']}",
            )

    # ------------------------------------------------------------------
    # New Contradiction #10: scaffold --candidate <N> picks candidate #2, refuses non-GO #3
    # ------------------------------------------------------------------
    def test_10_scaffold_candidate_flag_selects_chosen_scout_candidate(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            _init_clone_with_bare(tmp, "repo1", origin_url="https://github.com/org/repo1.git")
            _init_clone_with_bare(tmp, "repo2", origin_url="https://github.com/org/repo2.git")
            _init_clone_with_bare(tmp, "repo3", origin_url="https://github.com/org/repo3.git")
            state_dir = tmp / ".ngng-state"
            wt_root = tmp / "wts"
            manifest = _write_manifest(
                tmp / "repos.json",
                [
                    {"slug": "org/repo1", "local_dir": "repo1", "priority": 1, "default_branch": "main", "ecosystem": "python"},
                    {"slug": "org/repo2", "local_dir": "repo2", "priority": 2, "default_branch": "main", "ecosystem": "python"},
                    {"slug": "org/repo3", "local_dir": "repo3", "priority": 3, "default_branch": "main", "ecosystem": "python"},
                ],
            )

            def fake_gh(argv, cwd, timeout):
                if argv[:3] == ["gh", "issue", "list"]:
                    repo = argv[argv.index("--repo") + 1]
                    num = {"org/repo1": 11, "org/repo2": 22, "org/repo3": 33}[repo]
                    return common.CommandResult(
                        list(argv),
                        0,
                        json.dumps(
                            [
                                {
                                    "number": num,
                                    "title": f"CLI parser bug in {repo}",
                                    "body": "Repro:\n```\ncli --flag\n```\nFails on Windows path.",
                                    "labels": [{"name": "bug"}],
                                    "assignees": [],
                                    "url": f"https://github.com/{repo}/issues/{num}",
                                    "comments": [],
                                }
                            ]
                        ),
                        "",
                    )
                if argv[:3] == ["gh", "issue", "view"]:
                    return common.CommandResult(
                        list(argv),
                        0,
                        json.dumps({"state": "OPEN", "labels": [{"name": "bug"}], "assignees": []}),
                        "",
                    )
                if argv[:3] == ["gh", "pr", "list"]:
                    repo = argv[argv.index("--repo") + 1]
                    if repo == "org/repo3":
                        return common.CommandResult(
                            list(argv),
                            0,
                            json.dumps([{"number": 300, "title": "Fixes #33", "body": "", "url": "https://example.com/300"}]),
                            "",
                        )
                    return common.CommandResult(list(argv), 0, "[]", "")
                return common.run_cmd(argv, cwd, timeout)

            ngng.run_scout(manifest, tmp, state_dir, top=3, runner=fake_gh)

            # Pick candidate #2 explicitly via --candidate 2
            rc2 = stage04.main(
                [
                    "--state-dir",
                    str(state_dir),
                    "--worktree-root",
                    str(wt_root),
                    "--no-fetch",
                    "--candidate",
                    "2",
                ]
            )
            self.assertEqual(rc2, 0)
            sess = common.read_json_state(state_dir / "session.json", expected_schema_type="session")
            self.assertEqual(sess["repo"], "org/repo2")
            self.assertEqual(sess["issue"]["number"], 22)

            # Candidate #3 is SKIP -> must fail
            rc3 = stage04.main(
                [
                    "--state-dir",
                    str(state_dir),
                    "--worktree-root",
                    str(wt_root),
                    "--no-fetch",
                    "--candidate",
                    "3",
                ]
            )
            self.assertNotEqual(rc3, 0)

    # ------------------------------------------------------------------
    # Not Touched #11: Leak scanner (hf_, /c/Users/..., C:\Users\..., allow deletions)
    # ------------------------------------------------------------------
    def test_11_leak_scanner_catches_hf_msys_escaped_win_and_allows_deletions(self) -> None:
        self.assertTrue(
            common.scan_text_for_leaks("token = 'hf_abcdefghijklmnopqrstuvwxyz1234'"),
            "Failed to detect hf_ token",
        )
        self.assertTrue(
            common.scan_text_for_leaks("path = '/c/Users/alice/project/file.py'"),
            "Failed to detect MSYS /c/Users/... path",
        )
        self.assertTrue(
            common.scan_text_for_leaks('path = "C:\\\\Users\\\\alice\\\\project"'),
            "Failed to detect escaped C:\\Users\\... path",
        )

        # Real git diff removing a hardcoded Windows path must PASS verify_patch
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            _init_clone_with_bare(
                tmp,
                "demo",
                origin_url="https://github.com/upstream-org/demo.git",
                initial_files={"cfg.py": 'DATA = "C:\\Users\\olddev\\data"\n'},
            )
            state_dir = tmp / ".ngng-state"
            wt_root = tmp / "wts"
            manifest = _write_manifest(
                tmp / "repos.json",
                [{"slug": "upstream-org/demo", "local_dir": "demo", "priority": 1, "default_branch": "main", "ecosystem": "python"}],
            )
            stage01.sync_repos(manifest, tmp, state_dir)
            common.write_json_atomic(
                state_dir / "preflight.json",
                {
                    "verdict": "GO",
                    "reasons": ["ok"],
                    "repo": "upstream-org/demo",
                    "gh_checked": True,
                    "gh_error": None,
                    "issue": {"number": 88, "title": "Remove hardcoded path", "url": "https://example.com/88"},
                    "policy": {"target_branch": "main", "dco_required": False},
                    "competing_prs": {"direct_issue_refs": [], "file_overlaps": []},
                    "maintainer_comment_draft": None,
                },
                schema_type="preflight",
            )
            sess = stage04.scaffold_worktree(state_dir, worktree_root=wt_root, fetch=False)
            wt = Path(sess["worktree_path"])
            (wt / "cfg.py").write_text('import os\nDATA = os.environ.get("DATA_DIR", ".")\n', encoding="utf-8")
            _git(wt, "add", "cfg.py")
            _git(wt, "commit", "-m", "fix: remove hardcoded path")

            ver = stage05.verify_patch(
                state_dir,
                commands=[f'"{sys.executable}" -c "print(1)"'],
            )
            self.assertTrue(
                ver["passed"],
                f"Diff removing a hardcoded path was wrongly blocked: {ver['failures']}",
            )
            self.assertEqual(ver["leak_findings"], [])

    # ------------------------------------------------------------------
    # Not Touched #12: GPU filter strips env boilerplate & catches kernel issues
    # ------------------------------------------------------------------
    def test_12_gpu_filter_strips_env_boilerplate_and_catches_kernel_issues(self) -> None:
        # False positive 1: CPU CLI bug with GPU listed only in Your current environment section
        body_env = (
            "### Your current environment\n"
            "GPU: NVIDIA RTX 4090\n"
            "CUDA Version: 12.4\n"
            "VRAM: 24GB\n\n"
            "### Describe the bug\n"
            "Passing --config-file with a relative JSON path crashes the CLI parser.\n"
        )
        is_gpu, _, _ = stage02.classify_gpu_only("CLI --config-file parser error", body_env, ["bug"])
        self.assertFalse(is_gpu, "CPU CLI bug was wrongly dropped due to environment section GPU info")

        # False positive 2: negated CUDA / running on CPU
        is_gpu2, _, _ = stage02.classify_gpu_only(
            "Startup crash when CUDA is not available",
            "Running on CPU when torch.cuda.is_available() == False raises KeyError.",
            ["bug"],
        )
        self.assertFalse(is_gpu2, "CPU-only negated-CUDA bug was wrongly dropped as GPU-only")

        # False negative 1: Marlin FP8 TP=4 Hopper kernel bug (no literal 'cuda' or 'gpu')
        is_gpu3, _, _ = stage02.classify_gpu_only(
            "Marlin FP8 quantization kernel fails at TP=4 on Hopper",
            "Reproduces with awq/fp8 weights on sm_90.",
            ["bug"],
        )
        self.assertTrue(is_gpu3, "Marlin FP8 TP=4 Hopper kernel bug was wrongly kept as CPU")

        # False negative 2: Triton / FlashAttention kernel crash
        is_gpu4, _, _ = stage02.classify_gpu_only(
            "Triton kernel illegal memory access on sm_90",
            "Fails inside triton autotune with mxfp4.",
            ["bug"],
        )
        self.assertTrue(is_gpu4, "Triton sm_90 kernel bug was wrongly kept as CPU")

    # ------------------------------------------------------------------
    # Not Touched #13: Stages 1-3 & scout print no tracebacks; scout exits nonzero when gh missing
    # ------------------------------------------------------------------
    def test_13_cli_stages_1_to_3_and_scout_no_tracebacks_and_nonzero_on_missing_gh(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            missing_manifest = tmp / "does_not_exist.json"
            missing_state = tmp / "no_state"

            cases = [
                [sys.executable, str(SCRIPTS_DIR / "01_sync_repos.py"), "--manifest", str(missing_manifest), "--state-dir", str(missing_state)],
                [sys.executable, str(SCRIPTS_DIR / "02_mine_cpu_issues.py"), "--state-dir", str(missing_state)],
                [sys.executable, str(SCRIPTS_DIR / "03_preflight_policy.py"), "--state-dir", str(missing_state)],
                [sys.executable, str(SCRIPTS_DIR / "ngng.py"), "scout", "--manifest", str(missing_manifest), "--state-dir", str(missing_state)],
            ]
            for argv in cases:
                res = subprocess.run(argv, check=False, shell=False, capture_output=True, text=True, timeout=30)
                self.assertNotEqual(res.returncode, 0, f"Expected nonzero exit for {argv}")
                combined = res.stdout + res.stderr
                self.assertNotIn("Traceback (most recent call last):", combined, f"Traceback leaked for {argv}:\n{combined}")

            # Scout when gh is missing from PATH must exit nonzero and print no traceback
            _init_clone_with_bare(tmp, "demo", origin_url="https://github.com/org/demo.git")
            manifest = _write_manifest(
                tmp / "repos.json",
                [{"slug": "org/demo", "local_dir": "demo", "priority": 1, "default_branch": "main", "ecosystem": "python"}],
            )
            # Keep git on PATH (so sync works) but exclude gh
            git_dir = str(Path(shutil.which("git")).parent) if shutil.which("git") else ""
            clean_env = dict(os.environ)
            # Put an empty shim dir first and only git_dir if gh isn't in git_dir;
            # better: create a temp dir containing only a symlink/copy or check if gh is in git_dir
            empty_dir = tmp / "empty_bin"
            empty_dir.mkdir()
            if git_dir and not (Path(git_dir) / ("gh.exe" if os.name == "nt" else "gh")).exists():
                clean_env["PATH"] = f"{empty_dir}{os.pathsep}{git_dir}"
            else:
                clean_env["PATH"] = str(empty_dir)

            res = subprocess.run(
                [
                    sys.executable,
                    str(SCRIPTS_DIR / "ngng.py"),
                    "scout",
                    "--manifest",
                    str(manifest),
                    "--repos-root",
                    str(tmp),
                    "--state-dir",
                    str(tmp / "state_nogh"),
                ],
                check=False,
                shell=False,
                capture_output=True,
                text=True,
                env=clean_env,
                timeout=30,
            )
            self.assertNotEqual(res.returncode, 0, f"scout exited 0 when gh was missing! stdout={res.stdout} stderr={res.stderr}")
            self.assertNotIn("Traceback (most recent call last):", res.stdout + res.stderr)

    # ------------------------------------------------------------------
    # Not Touched #14: Sabotage / mutation gate coverage
    # ------------------------------------------------------------------
    def test_14_sabotage_gates_coverage(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            _, _clone = _init_clone_with_bare(
                tmp,
                "demo",
                origin_url="https://github.com/org/demo.git",
                fork_url="https://github.com/octocat/demo.git",
            )
            state_dir = tmp / ".ngng-state"
            wt_root = tmp / "wts"
            manifest = _write_manifest(
                tmp / "repos.json",
                [{"slug": "org/demo", "local_dir": "demo", "priority": 1, "default_branch": "main", "ecosystem": "python"}],
            )
            stage01.sync_repos(manifest, tmp, state_dir)

            # 14a: Assigned issue & closed issue blocked in preflight
            def gh_assigned(argv, cwd, timeout):
                if argv[:3] == ["gh", "issue", "view"]:
                    return common.CommandResult(
                        list(argv),
                        0,
                        json.dumps({"state": "OPEN", "labels": [], "assignees": [{"login": "dev1"}]}),
                        "",
                    )
                if argv[:2] == ["gh", "pr"]:
                    return common.CommandResult(list(argv), 0, "[]", "")
                return common.run_cmd(argv, cwd, timeout)

            pf_assigned = stage03.preflight_policy(
                state_dir, repo_slug="org/demo", issue_number=1, issue_title="Assigned", runner=gh_assigned
            )
            self.assertEqual(pf_assigned["verdict"], "SKIP", "Assigned issue was not blocked in preflight!")

            def gh_closed(argv, cwd, timeout):
                if argv[:3] == ["gh", "issue", "view"]:
                    return common.CommandResult(
                        list(argv),
                        0,
                        json.dumps({"state": "CLOSED", "labels": [], "assignees": []}),
                        "",
                    )
                if argv[:2] == ["gh", "pr"]:
                    return common.CommandResult(list(argv), 0, "[]", "")
                return common.run_cmd(argv, cwd, timeout)

            pf_closed = stage03.preflight_policy(
                state_dir, repo_slug="org/demo", issue_number=2, issue_title="Closed", runner=gh_closed
            )
            self.assertEqual(pf_closed["verdict"], "SKIP", "Closed issue was not blocked in preflight!")

            # 14b: Assigned issue filtered in mine
            def gh_mine_assigned(argv, cwd, timeout):
                if argv[:3] == ["gh", "issue", "list"]:
                    return common.CommandResult(
                        list(argv),
                        0,
                        json.dumps(
                            [
                                {
                                    "number": 1,
                                    "title": "CLI bug",
                                    "body": "Simple repro on CPU.",
                                    "labels": [{"name": "bug"}],
                                    "assignees": [{"login": "dev1"}],
                                    "url": "https://github.com/org/demo/issues/1",
                                    "comments": [],
                                }
                            ]
                        ),
                        "",
                    )
                return common.run_cmd(argv, cwd, timeout)

            mined = stage02.mine_cpu_issues(state_dir, runner=gh_mine_assigned)
            self.assertEqual(mined["candidates"], [])

            # 14c: Empty commit, failed --cmd, file limit exceeded, post-verify clean commit
            def gh_clean(argv, cwd, timeout):
                if argv[:3] == ["gh", "issue", "view"]:
                    return common.CommandResult(
                        list(argv), 0, json.dumps({"state": "OPEN", "labels": [], "assignees": []}), ""
                    )
                if argv[:2] == ["gh", "pr"]:
                    return common.CommandResult(list(argv), 0, "[]", "")
                if argv[:3] == ["gh", "api", "user"]:
                    return common.CommandResult(list(argv), 0, "octocat\n", "")
                return common.run_cmd(argv, cwd, timeout)

            stage03.preflight_policy(
                state_dir, repo_slug="org/demo", issue_number=3, issue_title="Gate checks", runner=gh_clean
            )
            sess = stage04.scaffold_worktree(
                state_dir, fetch=False, worktree_root=wt_root, fork_remote="fork", fork_owner="octocat"
            )
            wt = Path(sess["worktree_path"])

            # Empty commit must fail verify
            _git(wt, "commit", "--allow-empty", "-m", "empty commit")
            ver_empty = stage05.verify_patch(state_dir, commands=[f'"{sys.executable}" -c "print(1)"'])
            self.assertFalse(ver_empty["passed"], "Empty commit passed verify!")

            # File count limit exceeded (6 files on lane 1)
            for idx in range(6):
                (wt / f"f{idx}.py").write_text(f"v = {idx}\n", encoding="utf-8")
            _git(wt, "add", ".")
            _git(wt, "commit", "-m", "too many files")
            ver_files = stage05.verify_patch(state_dir, lane=1, commands=[f'"{sys.executable}" -c "print(1)"'])
            self.assertFalse(ver_files["passed"], "6-file diff passed lane 1 max_files=5!")

            # Reset to 1 clean file, fail command (exit 1)
            _git(wt, "reset", "--hard", sess["base_sha"])
            (wt / "app.py").write_text("def run():\n    return 2\n", encoding="utf-8")
            _git(wt, "add", "app.py")
            _git(wt, "commit", "-m", "valid fix")
            ver_fail_cmd = stage05.verify_patch(
                state_dir, commands=[f'"{sys.executable}" -c "import sys; sys.exit(1)"']
            )
            self.assertFalse(ver_fail_cmd["passed"], "Failing --cmd passed verify!")

            # Pass verify, then add a clean post-verify commit -> bundle MUST fail
            ver_ok = stage05.verify_patch(state_dir, commands=[f'"{sys.executable}" -c "print(1)"'])
            self.assertTrue(ver_ok["passed"], ver_ok["failures"])
            (wt / "app.py").write_text("def run():\n    return 3\n", encoding="utf-8")
            _git(wt, "add", "app.py")
            _git(wt, "commit", "-m", "unverified second commit")
            with self.assertRaises(common.PolicyGateError):
                stage06.render_pr_bundle(state_dir, fork_remote="fork", fork_owner="octocat", runner=gh_clean)

    # ------------------------------------------------------------------
    # Ranking #15: Strip issue-template boilerplate before scoring CPU signals
    # ------------------------------------------------------------------
    def test_15_scoring_strips_issue_template_boilerplate(self) -> None:
        template_only_body = (
            "<!-- Please include config, json, path, documentation details -->\n"
            "### Before submitting a new issue\n"
            "- [x] I have searched the documentation and config guide for similar issues.\n"
            "- [x] I checked the json schema and path settings.\n"
            "### Your current environment\n"
            "OS: Linux\n"
            "### Describe the bug\n"
            "Something broke unexpectedly.\n"
        )
        real_prose_body = (
            "### Describe the bug\n"
            "The JSON config parser crashes on Windows path separators.\n"
        )
        _, _, hits_template = stage02.classify_gpu_only("Something broke", template_only_body, ["bug"])
        _, _, hits_real = stage02.classify_gpu_only("JSON config path bug", real_prose_body, ["bug"])

        for kw in ("config", "documentation", "json", "path"):
            self.assertNotIn(kw, hits_template, f"Template keyword {kw!r} leaked into cpu_hits: {hits_template}")
        score_template = stage02.score_candidate(2, {"body": template_only_body, "labels": ["bug"]}, hits_template)
        score_real = stage02.score_candidate(2, {"body": real_prose_body, "labels": ["bug"]}, hits_real)
        self.assertGreater(score_real, score_template)

    # ------------------------------------------------------------------
    # Ranking #16: Cap results at one per repo by default (--max-per-repo 1)
    # ------------------------------------------------------------------
    def test_16_mine_caps_one_per_repo_by_default(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            _init_clone_with_bare(tmp, "vllm", origin_url="https://github.com/vllm-project/vllm.git")
            _init_clone_with_bare(tmp, "ollama", origin_url="https://github.com/ollama/ollama.git")
            _init_clone_with_bare(tmp, "openhands", origin_url="https://github.com/OpenHands/OpenHands.git")
            state_dir = tmp / ".ngng-state"
            manifest = _write_manifest(
                tmp / "repos.json",
                [
                    {"slug": "vllm-project/vllm", "local_dir": "vllm", "priority": 2, "default_branch": "main", "ecosystem": "python"},
                    {"slug": "ollama/ollama", "local_dir": "ollama", "priority": 4, "default_branch": "main", "ecosystem": "go"},
                    {"slug": "OpenHands/OpenHands", "local_dir": "openhands", "priority": 8, "default_branch": "main", "ecosystem": "mixed"},
                ],
            )
            stage01.sync_repos(manifest, tmp, state_dir)

            def fake_gh(argv, cwd, timeout):
                if argv[:3] == ["gh", "issue", "list"]:
                    repo = argv[argv.index("--repo") + 1]
                    if repo == "vllm-project/vllm":
                        issues = [
                            {
                                "number": 100 + i,
                                "title": f"CLI json config parser bug #{i}",
                                "body": "Steps to reproduce:\n```\npython cli.py --config a.json\n```\nFails on path.",
                                "labels": [{"name": "bug"}, {"name": "good first issue"}],
                                "assignees": [],
                                "url": f"https://github.com/vllm-project/vllm/issues/{100 + i}",
                                "comments": [],
                            }
                            for i in range(4)
                        ]
                        return common.CommandResult(list(argv), 0, json.dumps(issues), "")
                    return common.CommandResult(
                        list(argv),
                        0,
                        json.dumps(
                            [
                                {
                                    "number": 50,
                                    "title": f"CLI bug in {repo}",
                                    "body": "Simple repro on Windows path parsing.",
                                    "labels": [{"name": "bug"}],
                                    "assignees": [],
                                    "url": f"https://github.com/{repo}/issues/50",
                                    "comments": [],
                                }
                            ]
                        ),
                        "",
                    )
                return common.run_cmd(argv, cwd, timeout)

            mined = stage02.mine_cpu_issues(state_dir, runner=fake_gh)
            top3 = mined["candidates"][:3]
            self.assertEqual(len(top3), 3)
            repos_in_top3 = [c["repo"] for c in top3]
            self.assertEqual(
                len(set(repos_in_top3)),
                3,
                f"Expected max 1 candidate per repo by default, got {repos_in_top3}",
            )



def _issue(number: int, title: str = "CLI parser bug", labels: tuple[str, ...] = ()) -> dict:
    return {
        "number": number,
        "title": title,
        "body": "Steps to reproduce: run the CLI with a JSON config.",
        "labels": [{"name": name} for name in labels],
        "assignees": [],
        "url": "",
        "comments": [],
    }


class TestLatestReview(unittest.TestCase):
    """One test per finding of the latest review, plus previously uncovered gates."""

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.state = self.tmp / ".ngng-state"
        self.issues: dict[str, list[dict]] = {}
        self.prs: list[dict] = []
        self.broken: set[str] = set()
        self.calls: list[list[str]] = []

    def gh(self, argv, cwd, timeout):
        """Fake gh; real git. Names in self.broken make that gh subcommand fail."""
        argv = list(argv)
        if argv[0] != "gh":
            return common.run_cmd(argv, cwd, timeout)
        self.calls.append(argv)
        name = " ".join(argv[1:3])
        if name in self.broken:
            return common.CommandResult(argv, 1, "", "HTTP 403")
        if name == "api user":
            return common.CommandResult(argv, 0, "me\n", "")
        if name == "issue view":
            out: object = {"state": "OPEN", "labels": [], "assignees": []}
        elif name == "issue list":
            out = self.issues.get(argv[argv.index("--repo") + 1], [])
        elif "--search" in argv:
            needle = argv[argv.index("--search") + 1]
            out = [p for p in self.prs if needle in p["title"]]
        else:
            out = self.prs[: int(argv[argv.index("--limit") + 1])]
        return common.CommandResult(argv, 0, json.dumps(out), "")

    def repos(self, *names: str, fork: bool = True, **extra) -> Path:
        for name in names:
            _init_clone_with_bare(
                self.tmp,
                name,
                origin_url=f"https://github.com/org/{name}.git",
                fork_url=f"https://github.com/me/{name}.git" if fork else None,
            )
        return _write_manifest(
            self.tmp / "repos.json",
            [
                {"slug": f"org/{name}", "local_dir": name, "priority": i, **extra}
                for i, name in enumerate(names, start=1)
            ],
        )

    def session(self, number: int = 5, **extra) -> Path:
        """Sync one repo, preflight it to GO and scaffold; return the worktree."""
        stage01.sync_repos(self.repos("demo", **extra), self.tmp, self.state, runner=self.gh)
        stage03.preflight_policy(self.state, "org/demo", number, "Bug", runner=self.gh)
        sess = stage04.scaffold_worktree(
            self.state, worktree_root=self.tmp / "wts", fetch=False, runner=self.gh
        )
        return Path(sess["worktree_path"])

    def verify(self) -> dict:
        return stage05.verify_patch(self.state, commands=[f'"{sys.executable}" -c "print(1)"'])

    # --- Must-fix 1: GPU filter -------------------------------------------------
    def test_cpu_tagged_issue_survives_cuda_mentions_in_body(self) -> None:
        # Shape of vllm#76772: a CPU-backend bug whose body cites related CUDA issues.
        body = (
            "Backend: CPU (CUDA_VISIBLE_DEVICES='')\n"
            "Related: #1 covers the CUDA KV-cache class; #2 covers triton kernels on H100."
        )
        is_gpu, _, _ = stage02.classify_gpu_only("[Bug]: [CPU] output capacity unchecked", body, [])
        self.assertFalse(is_gpu)

    def test_single_passing_gpu_mention_does_not_drop_cpu_bug(self) -> None:
        body = "The JSON schema parser rejects valid input. Seen on my RTX 4090 box."
        self.assertFalse(stage02.classify_gpu_only("Tokenizer crash", body, [])[0])

    def test_other_accelerator_backends_count_as_gpu(self) -> None:
        for title in ("[SYCL] SOFT_MAX returns wrong values", "cann: GELU_QUICK calls aclnnGelu"):
            self.assertTrue(stage02.classify_gpu_only(title, "gguf cli json", [])[0], title)

    def test_gpu_out_of_memory_is_not_cpu_only(self) -> None:
        self.assertTrue(
            stage02.classify_gpu_only("Out of memory", "CUDA OOM: no GPU memory left on H100", [])[0]
        )
        self.assertFalse(
            stage02.classify_gpu_only("Crash", "CUDA build on a host with no GPU", [])[0]
        )

    # --- Must-fix 2: stale GO through scaffold --candidate ----------------------
    def test_failed_scout_leaves_no_candidate_to_scaffold(self) -> None:
        manifest = self.repos("demo")
        self.issues = {"org/demo": [_issue(1)]}
        ngng.run_scout(manifest, self.tmp, self.state, runner=self.gh)
        self.broken = {"issue list"}
        with self.assertRaises(common.PipelineError):
            ngng.run_scout(manifest, self.tmp, self.state, runner=self.gh)
        with self.assertRaises(common.StateError):
            stage04.scaffold_worktree(
                self.state, worktree_root=self.tmp / "wts", candidate=1, fetch=False, runner=self.gh
            )

    # --- Must-fix 3: failed issue lookup ----------------------------------------
    def test_failed_issue_lookup_is_unverified_not_go(self) -> None:
        stage01.sync_repos(self.repos("demo"), self.tmp, self.state, runner=self.gh)
        self.broken = {"issue view"}
        pf = stage03.preflight_policy(self.state, "org/demo", 1, "Bug", runner=self.gh)
        self.assertEqual(pf["verdict"], "UNVERIFIED")
        self.assertFalse(pf["gh_checked"])

    def test_removed_gate_label_is_not_trusted_from_mining(self) -> None:
        manifest = self.repos("demo", required_issue_labels=["ready-for-dev"])
        stage01.sync_repos(manifest, self.tmp, self.state, runner=self.gh)
        pf = stage03.preflight_policy(
            self.state, "org/demo", 1, "Bug", issue_labels=["ready-for-dev"], runner=self.gh
        )
        self.assertEqual(pf["verdict"], "COMMENT_FIRST")

    # --- Must-fix 4: scaffold fetches upstream ----------------------------------
    def _stale_clone(self) -> tuple[Path, str]:
        """A clone whose origin gained a commit it has not fetched. Returns (bare, new sha)."""
        bare, _clone = _init_clone_with_bare(self.tmp, "demo")
        manifest = _write_manifest(
            self.tmp / "repos.json", [{"slug": "org/demo", "local_dir": "demo", "priority": 1}]
        )
        stage01.sync_repos(manifest, self.tmp, self.state, runner=self.gh)
        stage03.preflight_policy(self.state, "org/demo", 5, "Bug", runner=self.gh)
        other = self.tmp / "other"
        _git(self.tmp, "clone", str(bare), str(other))
        _git(other, "config", "user.name", "Upstream Dev")
        _git(other, "config", "user.email", "dev@example.com")
        _git(other, "commit", "--allow-empty", "-m", "newer upstream commit")
        _git(other, "push", "origin", "main")
        return bare, _git(other, "rev-parse", "HEAD")

    def test_scaffold_starts_from_freshly_fetched_upstream(self) -> None:
        _, newest = self._stale_clone()
        sess = stage04.scaffold_worktree(
            self.state, worktree_root=self.tmp / "wts", runner=self.gh
        )
        self.assertEqual(sess["base_sha"], newest)

    def test_scaffold_refuses_when_fetch_fails_unless_told_otherwise(self) -> None:
        bare, _ = self._stale_clone()
        bare.rename(self.tmp / "gone.git")
        with self.assertRaisesRegex(common.StateError, "no-fetch"):
            stage04.scaffold_worktree(self.state, worktree_root=self.tmp / "wts", runner=self.gh)
        sess = stage04.scaffold_worktree(
            self.state, worktree_root=self.tmp / "wts", fetch=False, runner=self.gh
        )
        self.assertEqual(sess["base_ref"], "origin/main")

    def test_scaffold_never_bases_work_on_the_fork(self) -> None:
        stage01.sync_repos(self.repos("demo", fork=False), self.tmp, self.state, runner=self.gh)
        _git(self.tmp / "demo", "remote", "set-url", "origin", "https://github.com/me/demo.git")
        stage03.preflight_policy(self.state, "org/demo", 5, "Bug", runner=self.gh)
        with self.assertRaisesRegex(common.StateError, "remote add upstream"):
            stage04.scaffold_worktree(self.state, worktree_root=self.tmp / "wts", runner=self.gh)

    # --- Scout ranking and speed ------------------------------------------------
    def test_scout_keeps_looking_until_it_has_enough_go_candidates(self) -> None:
        manifest = self.repos("a", "b", "c", "d")
        self.issues = {f"org/{n}": [_issue(i)] for i, n in enumerate("abcd", start=101)}
        self.prs = [{"number": 900, "title": "Fixes #101", "body": "", "url": "", "files": []}]
        summary = ngng.run_scout(manifest, self.tmp, self.state, top=3, runner=self.gh)
        results = summary["preflight_results"]
        self.assertEqual([r["verdict"] for r in results], ["GO", "GO", "GO", "SKIP"])
        self.assertEqual([r["index"] for r in results], [1, 2, 3, 4])
        self.assertEqual(results[3]["issue"], 101)
        # The top-ranked issue is a SKIP, so the promoted pick must be the next GO.
        self.assertEqual(summary["selected"], {"repo": "org/b", "issue": 102, "verdict": "GO"})
        pf = common.read_json_state(self.state / "preflight.json", "preflight")
        self.assertEqual(pf["issue"]["number"], 102)
        self.assertEqual(sum(c[1:3] == ["api", "user"] for c in self.calls), 1)

    def test_mine_exits_nonzero_when_every_repo_fails(self) -> None:
        stage01.sync_repos(self.repos("demo"), self.tmp, self.state, runner=self.gh)
        env = {**os.environ, "GH_CONFIG_DIR": str(self.tmp), "GH_TOKEN": "invalid", "GH_HOST": "gh.invalid"}
        res = subprocess.run(
            [sys.executable, str(SCRIPTS_DIR / "ngng.py"), "mine", "--state-dir", str(self.state)],
            capture_output=True, text=True, env=env, timeout=60, check=False,
        )
        self.assertEqual(res.returncode, 1, res.stdout + res.stderr)
        self.assertIn("org/demo", res.stderr)

    def test_emoji_title_does_not_crash_piped_output(self) -> None:
        code = (
            "import sys; sys.path.insert(0, sys.argv[1]); import ngng\n"
            "item = dict(index=1, repo='a/b', issue=1, score=1, verdict='GO',"
            " title='crash \\U0001f525', reasons=[])\n"
            "ngng.run_scout = lambda **kw: dict(repos_count=1, candidate_count=1,"
            " selected=None, preflight_results=[item])\n"
            "raise SystemExit(ngng.main(['scout']))"
        )
        env = {k: v for k, v in os.environ.items() if k != "PYTHONUTF8"}
        env["PYTHONIOENCODING"] = "cp1252"  # what a piped Windows process gets by default
        res = subprocess.run(
            [sys.executable, "-c", code, str(SCRIPTS_DIR)],
            capture_output=True, env=env, timeout=30, check=False,
        )
        self.assertEqual(res.returncode, 0, res.stderr.decode("utf-8", "replace"))
        self.assertIn("crash \U0001f525", res.stdout.decode("utf-8"))

    # --- File overlap, push target, titles --------------------------------------
    def test_truncated_file_overlap_scan_is_reported(self) -> None:
        stage01.sync_repos(self.repos("demo"), self.tmp, self.state, runner=self.gh)
        self.prs = [
            {"number": n, "title": "x", "body": "", "url": "", "files": [{"path": f"f{n}.py"}]}
            for n in range(900, 905)
        ]

        def run(limit: int) -> dict:
            return stage03.preflight_policy(
                self.state, "org/demo", 1, "Bug",
                target_files=["f904.py"], pr_scan_limit=limit, runner=self.gh,
            )

        partial = run(3)
        self.assertTrue(partial["competing_prs"]["file_scan_truncated"])
        self.assertTrue(any("3 newest open PRs" in r for r in partial["reasons"]))
        full = run(50)
        self.assertEqual(full["verdict"], "SKIP")
        self.assertFalse(full["competing_prs"]["file_scan_truncated"])

    def test_bundle_refuses_to_push_to_upstream(self) -> None:
        wt = self.session()
        (wt / "app.py").write_text("x = 1\n", encoding="utf-8")
        _git(wt, "commit", "-am", "fix")
        self.assertTrue(self.verify()["passed"])
        with self.assertRaisesRegex(common.PolicyGateError, "points at upstream"):
            stage06.render_pr_bundle(
                self.state, fork_remote="origin", fork_owner="me", runner=self.gh
            )
        ok = stage06.render_pr_bundle(self.state, runner=self.gh)
        self.assertIn("fork", ok["posix_commands"]["push"])

    def test_title_never_ends_with_a_backslash(self) -> None:
        self.assertEqual(common.sanitize_title("bad path C:\\dir\\"), "bad path C:\\dir")
        self.assertEqual(common.sanitize_title("a" * 9 + "\\" + "b", max_len=10), "a" * 9)

    # --- Leak scanner and DCO ---------------------------------------------------
    def test_leak_scanner_catches_quoted_home_wsl_and_plus_prefixed_lines(self) -> None:
        for text in ('"/home/alice"', "'/Users/alice'", "/mnt/c/Users/alice/x", "/cygdrive/c/Users/alice"):
            self.assertTrue(common.scan_text_for_leaks(text), text)
        for text in ("https://example.com/home/alice", "/homepage/alice", "src/home/view.py"):
            self.assertEqual(common.scan_text_for_leaks(text), [], text)

        wt = self.session()
        token = "ghp_" + "a1B2" * 8
        (wt / "notes.txt").write_text(f"++ {token}\n", encoding="utf-8")
        _git(wt, "add", ".")
        _git(wt, "commit", "-m", "add notes")
        _git(wt, "config", "color.ui", "always")
        ver = self.verify()
        self.assertFalse(ver["passed"])
        self.assertEqual(ver["leak_findings"][0]["kind"], "github_classic_pat")

    def test_dco_accepts_one_character_names_and_rejects_missing_ones(self) -> None:
        for good in ("\u674e <li@example.com>", "T <t@example.com>", "Ann B. Lee <a@example.com>"):
            self.assertTrue(stage05.SIGNED_OFF_RE.search(f"fix\n\nSigned-off-by: {good}\n"), good)
        for bad in ("<a@example.com>", "Ann Lee", "Ann <not-an-email>"):
            self.assertIsNone(stage05.SIGNED_OFF_RE.search(f"fix\n\nSigned-off-by: {bad}\n"), bad)

    # --- Upstream AI-contribution rules -----------------------------------------
    def test_ai_contribution_rules_are_surfaced(self) -> None:
        vllm = stage03.detect_policy_signals(
            "",
            "- [ ] I used vLLM's `/pr-checklist` skill. (Mandatory for agents, optional for humans).",
            agents_text="- **Human accountability.** Pure agent PRs are not allowed.",
        )
        self.assertTrue(vllm["pure_agent_prs_banned"])
        self.assertTrue(vllm["pr_checklist_required"])
        plain = stage03.detect_policy_signals("Run the tests before opening a PR.", "")
        self.assertFalse(plain["pure_agent_prs_banned"] or plain["pr_checklist_required"])

    # --- Gates earlier suites left uncovered ------------------------------------
    def test_excluded_labels_are_filtered_when_mining(self) -> None:
        stage01.sync_repos(self.repos("demo"), self.tmp, self.state, runner=self.gh)
        self.issues = {"org/demo": [_issue(1, labels=("wontfix",)), _issue(2)]}
        mined = stage02.mine_cpu_issues(self.state, max_per_repo=0, runner=self.gh)
        self.assertEqual([c["number"] for c in mined["candidates"]], [2])

    def test_worktree_inside_the_clone_is_refused(self) -> None:
        stage01.sync_repos(self.repos("demo"), self.tmp, self.state, runner=self.gh)
        stage03.preflight_policy(self.state, "org/demo", 1, "Bug", runner=self.gh)
        with self.assertRaises(common.PathTraversalError):
            stage04.scaffold_worktree(
                self.state, worktree_root=self.tmp / "demo" / "wts", fetch=False, runner=self.gh
            )

    def test_dirty_clone_is_reported_dirty_and_not_pulled(self) -> None:
        manifest = self.repos("demo")
        (self.tmp / "demo" / "app.py").write_text("local edit\n", encoding="utf-8")
        payload = stage01.sync_repos(manifest, self.tmp, self.state, pull=True, runner=self.gh)
        self.assertEqual(payload["repos"][0]["status"], "dirty")
        self.assertFalse(payload["repos"][0]["pulled"])

    def test_bundle_rejects_verification_from_another_repo(self) -> None:
        wt = self.session()
        (wt / "app.py").write_text("x = 1\n", encoding="utf-8")
        _git(wt, "commit", "-am", "fix")
        self.verify()
        path = self.state / "verification.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        path.write_text(json.dumps({**data, "repo": "org/other"}), encoding="utf-8")
        with self.assertRaisesRegex(common.PolicyGateError, "does not match session"):
            stage06.render_pr_bundle(self.state, runner=self.gh)


if __name__ == "__main__":
    unittest.main()
