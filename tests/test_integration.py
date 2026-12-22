"""End-to-end 6-stage integration tests using real local git repos and worktrees."""

from __future__ import annotations

import importlib
import json
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import _common

stage01 = importlib.import_module("01_sync_repos")
stage02 = importlib.import_module("02_mine_cpu_issues")
stage03 = importlib.import_module("03_preflight_policy")
stage04 = importlib.import_module("04_scaffold_worktree")
stage05 = importlib.import_module("05_verify_patch")
stage06 = importlib.import_module("06_render_pr_bundle")
ngng = importlib.import_module("ngng")


def _git(cwd: Path, *args: str) -> _common.CommandResult:
    res = _common.run_cmd(["git", *args], cwd=cwd, timeout=30.0)
    if res.returncode != 0:
        raise AssertionError(f"git {' '.join(args)} failed: {res.stderr}\n{res.stdout}")
    return res


def _create_temp_git_repo(
    base_dir: Path,
    repo_name: str,
    contributing_rel: str = "CONTRIBUTING.md",
    contributing_md: str = "# Contributing\nRun unit tests before submitting.\n",
    pr_template_md: str = "## Checklist\n- [ ] Added unit test\n",
    default_branch: str = "main",
    add_github_remotes: tuple[str, str | None] | None = None,
) -> Path:
    """Create a real bare origin + local clone with a sample Python module and test."""
    bare = base_dir / f"{repo_name}.git"
    clone = base_dir / repo_name
    _git(base_dir, "init", "--bare", str(bare))
    _git(base_dir, "clone", str(bare), str(clone))
    _git(clone, "checkout", "-B", default_branch)
    _git(clone, "config", "user.name", "Test Contributor")
    _git(clone, "config", "user.email", "test@example.com")

    contrib_path = clone / contributing_rel
    contrib_path.parent.mkdir(parents=True, exist_ok=True)
    contrib_path.write_text(contributing_md, encoding="utf-8")

    gh_dir = clone / ".github"
    gh_dir.mkdir(parents=True, exist_ok=True)
    (gh_dir / "PULL_REQUEST_TEMPLATE.md").write_text(pr_template_md, encoding="utf-8")

    (clone / ".gitignore").write_text("__pycache__/\n*.pyc\n", encoding="utf-8")
    (clone / "parser.py").write_text(
        "def parse_port(val: str) -> int:\n    return int(val)\n",
        encoding="utf-8",
    )
    (clone / "test_parser.py").write_text(
        "import unittest\n"
        "from parser import parse_port\n\n"
        "class TestParser(unittest.TestCase):\n"
        "    def test_basic(self):\n"
        "        self.assertEqual(parse_port('8080'), 8080)\n\n"
        "if __name__ == '__main__':\n"
        "    unittest.main()\n",
        encoding="utf-8",
    )

    _git(clone, "add", ".")
    _git(clone, "commit", "-m", "Initial commit")
    _git(clone, "push", "-u", "origin", default_branch)

    if add_github_remotes is not None:
        upstream_url, fork_url = add_github_remotes
        _git(clone, "remote", "set-url", "origin", upstream_url)
        if fork_url is not None:
            _git(clone, "remote", "add", "fork", fork_url)

    return clone


def _make_hybrid_runner(
    issues_by_repo: dict[str, list[dict[str, Any]]],
    prs_by_repo: dict[str, list[dict[str, Any]]],
    fail_gh_prs: bool = False,
    recorded_gh_calls: list[list[str]] | None = None,
) -> _common.CommandRunner:
    """Delegate real git/python calls to run_cmd while mocking gh queries deterministically."""

    def runner(argv, cwd, timeout):
        cmd = list(argv)
        if cmd and cmd[0] == "gh":
            if recorded_gh_calls is not None:
                recorded_gh_calls.append(cmd)
            if cmd[1:3] == ["api", "user"]:
                return _common.CommandResult(cmd, 0, "devuser\n", "")
            repo = cmd[cmd.index("--repo") + 1]
            if cmd[1:3] == ["issue", "view"]:
                return _common.CommandResult(cmd, 0, json.dumps({"state": "OPEN", "labels": [], "assignees": []}), "")
            if cmd[1:3] == ["issue", "list"]:
                return _common.CommandResult(cmd, 0, json.dumps(issues_by_repo.get(repo, [])), "")
            if cmd[1:3] == ["pr", "list"]:
                if fail_gh_prs:
                    return _common.CommandResult(cmd, 1, "", "gh auth token expired")
                return _common.CommandResult(cmd, 0, json.dumps(prs_by_repo.get(repo, [])), "")
            return _common.CommandResult(cmd, 1, "", "Unexpected gh subcommand")
        return _common.run_cmd(cmd, cwd=cwd, timeout=timeout)

    return runner


class TestEndToEndPipeline(unittest.TestCase):
    def test_full_six_stage_pipeline_with_fork_remote_and_stderr_unittest(self) -> None:
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            root = Path(tmp)
            repos_root = root / "repos"
            repos_root.mkdir()
            wt_root = root / "worktrees"
            state_dir = root / ".ngng-state"

            clone = _create_temp_git_repo(
                repos_root,
                "demo-repo",
                add_github_remotes=(
                    "https://github.com/demo-org/demo-repo.git",
                    "https://github.com/devuser/demo-repo.git",
                ),
            )
            manifest = root / "repos.json"
            manifest.write_text(
                json.dumps(
                    {
                        "schema_version": "1.0",
                        "repos": [
                            {
                                "slug": "demo-org/demo-repo",
                                "local_dir": "demo-repo",
                                "priority": 1,
                                "default_branch": "main",
                                "ecosystem": "python",
                                "outside_prs_policy": "open",
                                "gpu_ci_note": "CUDA CI jobs not run locally (CPU-only host).",
                            }
                        ],
                    }
                ),
                encoding="utf-8",
            )

            runner = _make_hybrid_runner(
                issues_by_repo={
                    "demo-org/demo-repo": [
                        {
                            "number": 42,
                            "title": "Parser doesn't strip whitespace around port string",
                            "body": "Steps to reproduce:\n\x60\x60\x60\nparse_port(' 8080 ')\n\x60\x60\x60",
                            "labels": [{"name": "bug"}],
                            "assignees": [],
                            "url": "https://github.com/demo-org/demo-repo/issues/42",
                            "comments": [],
                        }
                    ]
                },
                prs_by_repo={"demo-org/demo-repo": []},
            )

            s1 = stage01.sync_repos(manifest, repos_root, state_dir, pull=False, runner=runner)
            self.assertEqual(s1["repos"][0]["status"], "clean")
            self.assertEqual(s1["repos"][0]["fork_remote"], "fork")
            self.assertEqual(s1["repos"][0]["fork_owner"], "devuser")

            s2 = stage02.mine_cpu_issues(state_dir, runner=runner)
            self.assertEqual(s2["summary"]["candidate_count"], 1)

            s3 = stage03.preflight_policy(state_dir, runner=runner)
            self.assertEqual(s3["verdict"], "GO")

            s4 = stage04.scaffold_worktree(state_dir, worktree_root=wt_root, fetch=False, runner=runner)
            wt_path = Path(s4["worktree_path"])
            try:
                (wt_path / "parser.py").write_text(
                    "def parse_port(val: str) -> int:\n    return int(val.strip())\n",
                    encoding="utf-8",
                )
                (wt_path / "test_parser.py").write_text(
                    "import unittest\n"
                    "from parser import parse_port\n\n"
                    "class TestParser(unittest.TestCase):\n"
                    "    def test_basic(self):\n"
                    "        self.assertEqual(parse_port('8080'), 8080)\n"
                    "    def test_whitespace(self):\n"
                    "        self.assertEqual(parse_port(' 8080 '), 8080)\n\n"
                    "if __name__ == '__main__':\n"
                    "    unittest.main()\n",
                    encoding="utf-8",
                )
                _git(wt_path, "add", "parser.py", "test_parser.py")
                _git(wt_path, "commit", "-m", "fix: strip whitespace in parse_port")

                cmd = f'"{sys.executable}" -m unittest test_parser.py -v'
                s5 = stage05.verify_patch(state_dir, commands=[cmd], runner=runner)
                self.assertTrue(s5["passed"], f"Verification failed: {s5['failures']}")

                s6 = stage06.render_pr_bundle(
                    state_dir,
                    summary="Strip leading/trailing whitespace in parse_port and add regression test.",
                    runner=runner,
                )
                pr_body = Path(s6["pr_body_path"]).read_text(encoding="utf-8")
                self.assertIn("Fixes #42", pr_body)
                # Contradiction 6: unittest stderr summary MUST appear verbatim in pr_body.md
                self.assertIn("Ran 2 tests", pr_body)
                self.assertIn("OK", pr_body)
                # Bug 4: push targets fork, NOT upstream origin, and PR uses --head devuser:<branch>
                self.assertFalse(s6["fork_missing"])
                self.assertIn("push -u fork ", s6["posix_commands"]["push"])
                self.assertIn("devuser:fix/42-", s6["posix_commands"]["pr_create"])
                self.assertIn("push -u 'fork' ", s6["powershell_commands"]["push"])
                self.assertIn("devuser:fix/42-", s6["powershell_commands"]["pr_create"])
                self.assertIn("doesn''t", s6["powershell_commands"]["pr_create"])
            finally:
                _common.run_cmd(["git", "worktree", "remove", "--force", str(wt_path)], cwd=clone)

    def test_scout_top_3_promotes_first_go_not_last_and_avoids_files_query(self) -> None:
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            root = Path(tmp)
            repos_root = root / "repos"
            repos_root.mkdir()
            state_dir = root / ".ngng-state"

            _create_temp_git_repo(repos_root, "demo-repo")
            manifest = root / "repos.json"
            manifest.write_text(
                json.dumps(
                    {
                        "schema_version": "1.0",
                        "repos": [
                            {
                                "slug": "demo-org/demo-repo",
                                "local_dir": "demo-repo",
                                "priority": 1,
                                "default_branch": "main",
                                "ecosystem": "python",
                                "outside_prs_policy": "open",
                                "gpu_ci_note": "none",
                            }
                        ],
                    }
                ),
                encoding="utf-8",
            )
            gh_calls: list[list[str]] = []
            runner = _make_hybrid_runner(
                issues_by_repo={
                    "demo-org/demo-repo": [
                        {
                            "number": 10,
                            "title": "Parser CLI bug on Windows path",
                            "body": "Steps to reproduce:\n\x60\x60\x60\nparse()\n\x60\x60\x60\nExpected: ok Actual: fail",
                            "labels": [{"name": "bug"}, {"name": "good first issue"}],
                            "assignees": [],
                            "url": "https://github.com/demo-org/demo-repo/issues/10",
                            "comments": [],
                        },
                        {
                            "number": 20,
                            "title": "Config parser bug",
                            "body": "Steps to reproduce:\n\x60\x60\x60\nload()\n\x60\x60\x60",
                            "labels": [{"name": "bug"}],
                            "assignees": [],
                            "url": "https://github.com/demo-org/demo-repo/issues/20",
                            "comments": [],
                        },
                        {
                            "number": 30,
                            "title": "Minor readme issue",
                            "body": "short",
                            "labels": [],
                            "assignees": [],
                            "url": "https://github.com/demo-org/demo-repo/issues/30",
                            "comments": [],
                        },
                    ]
                },
                prs_by_repo={"demo-org/demo-repo": []},
                recorded_gh_calls=gh_calls,
            )

            summary = ngng.run_scout(manifest, repos_root, state_dir, top=3, max_per_repo=0, runner=runner)
            self.assertEqual(summary["selected"]["issue"], 10)
            self.assertEqual(summary["selected"]["verdict"], "GO")

            # Bug 1: preflight.json MUST be #10 (top GO), NOT #30 (last)!
            active_pf = _common.read_json_state(state_dir / "preflight.json", expected_schema_type="preflight")
            self.assertEqual(active_pf["issue"]["number"], 10)
            self.assertTrue((state_dir / "preflight_demo-org-demo-repo_10.json").is_file())
            self.assertTrue((state_dir / "preflight_demo-org-demo-repo_30.json").is_file())
            self.assertTrue((state_dir / "scout_summary.json").is_file())

            # Efficiency fix: preflight gh pr list uses --search and omits 'files' when no --target-file
            pr_calls = [c for c in gh_calls if c[1:3] == ["pr", "list"]]
            self.assertEqual(len(pr_calls), 3)
            for c in pr_calls:
                self.assertIn("--search", c)
                self.assertNotIn("files", c[c.index("--json") + 1])

    def test_unverified_comment_first_and_skip_block_scaffold(self) -> None:
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            root = Path(tmp)
            repos_root = root / "repos"
            repos_root.mkdir()
            state_dir = root / ".ngng-state"

            # Open-WebUI realistic fixture
            _create_temp_git_repo(
                repos_root,
                "open-webui",
                pr_template_md=(
                    "1. DO NOT OPEN A CODE PULL REQUEST unless a maintainer explicitly asked you to.\n"
                    "2. Target the \x60dev\x60 branch. PRs targeting \x60main\x60 will be closed.\n"
                    "3. Do not delete the Contributor License Agreement section.\n"
                ),
                default_branch="dev",
            )
            _create_temp_git_repo(repos_root, "normal-repo")

            manifest = root / "repos.json"
            manifest.write_text(
                json.dumps(
                    {
                        "schema_version": "1.0",
                        "repos": [
                            {
                                "slug": "open-webui/open-webui",
                                "local_dir": "open-webui",
                                "priority": 7,
                                "default_branch": "dev",
                                "ecosystem": "mixed",
                                "outside_prs_policy": "maintainer_approval",
                                "cla_required": True,
                                "gpu_ci_note": "none",
                            },
                            {
                                "slug": "demo-org/normal-repo",
                                "local_dir": "normal-repo",
                                "priority": 2,
                                "default_branch": "main",
                                "ecosystem": "python",
                                "outside_prs_policy": "open",
                                "gpu_ci_note": "none",
                            },
                        ],
                    }
                ),
                encoding="utf-8",
            )
            runner_ok = _make_hybrid_runner({}, {})
            stage01.sync_repos(manifest, repos_root, state_dir, runner=runner_ok)

            # Bug 6: open-webui emits COMMENT_FIRST + dev branch
            pf_owui = stage03.preflight_policy(
                state_dir,
                repo_slug="open-webui/open-webui",
                issue_number=99,
                issue_title="TTS fix",
                skip_gh=True,
                runner=runner_ok,
            )
            self.assertEqual(pf_owui["verdict"], "COMMENT_FIRST")
            self.assertEqual(pf_owui["policy"]["target_branch"], "dev")
            self.assertNotIn("reproduced", (pf_owui["maintainer_comment_draft"] or "").lower())
            with self.assertRaises(_common.PolicyGateError):
                stage04.scaffold_worktree(state_dir, worktree_root=root / "wt1", fetch=False, runner=runner_ok)

            # Bug 5: --skip-gh on normal repo emits UNVERIFIED (NEVER GO)
            pf_skip_gh = stage03.preflight_policy(
                state_dir,
                repo_slug="demo-org/normal-repo",
                issue_number=11,
                issue_title="Bug",
                skip_gh=True,
                runner=runner_ok,
            )
            self.assertEqual(pf_skip_gh["verdict"], "UNVERIFIED")
            with self.assertRaises(_common.PolicyGateError):
                stage04.scaffold_worktree(state_dir, worktree_root=root / "wt2", fetch=False, runner=runner_ok)

            # Bug 5: failed gh call emits UNVERIFIED (NEVER GO)
            runner_fail_gh = _make_hybrid_runner({}, {}, fail_gh_prs=True)
            pf_fail_gh = stage03.preflight_policy(
                state_dir,
                repo_slug="demo-org/normal-repo",
                issue_number=11,
                issue_title="Bug",
                runner=runner_fail_gh,
            )
            self.assertEqual(pf_fail_gh["verdict"], "UNVERIFIED")
            with self.assertRaises(_common.PolicyGateError):
                stage04.scaffold_worktree(state_dir, worktree_root=root / "wt3", fetch=False, runner=runner_ok)

    def test_vllm_dco_check_and_missing_fork_warning(self) -> None:
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            root = Path(tmp)
            repos_root = root / "repos"
            repos_root.mkdir()
            wt_root = root / "wt"
            state_dir = root / ".ngng-state"

            clone = _create_temp_git_repo(
                repos_root,
                "vllm",
                contributing_rel="docs/contributing/README.md",
                contributing_md="All commits must be signed off with git commit -s (DCO Signed-off-by).",
                add_github_remotes=("https://github.com/vllm-project/vllm.git", None),
            )
            manifest = root / "repos.json"
            manifest.write_text(
                json.dumps(
                    {
                        "schema_version": "1.0",
                        "repos": [
                            {
                                "slug": "vllm-project/vllm",
                                "local_dir": "vllm",
                                "priority": 2,
                                "default_branch": "main",
                                "ecosystem": "python",
                                "outside_prs_policy": "open",
                                "dco_required": True,
                                "gpu_ci_note": "Buildkite CUDA CI not run locally.",
                            }
                        ],
                    }
                ),
                encoding="utf-8",
            )
            runner = _make_hybrid_runner({}, {"vllm-project/vllm": []})
            stage01.sync_repos(manifest, repos_root, state_dir, runner=runner)
            pf = stage03.preflight_policy(
                state_dir,
                repo_slug="vllm-project/vllm",
                issue_number=55,
                issue_title="Tool parser fix",
                runner=runner,
            )
            self.assertEqual(pf["verdict"], "GO")
            self.assertTrue(pf["policy"]["dco_required"])

            s4 = stage04.scaffold_worktree(state_dir, worktree_root=wt_root, fetch=False, runner=runner)
            wt_path = Path(s4["worktree_path"])
            try:
                (wt_path / "parser.py").write_text(
                    "def parse_port(val: str) -> int:\n    return int(val.strip())\n",
                    encoding="utf-8",
                )
                _git(wt_path, "add", "parser.py")
                # Commit WITHOUT DCO sign-off -> Stage 5 MUST fail
                _git(wt_path, "commit", "-m", "fix: unsigned commit")
                cmd = f'"{sys.executable}" -m unittest test_parser.py'
                v_fail = stage05.verify_patch(state_dir, commands=[cmd], runner=runner)
                self.assertFalse(v_fail["passed"])
                self.assertTrue(any("DCO" in f for f in v_fail["failures"]))

                # Amend WITH DCO sign-off -> Stage 5 PASSES
                _git(wt_path, "commit", "--amend", "-s", "--no-edit")
                v_ok = stage05.verify_patch(state_dir, commands=[cmd], runner=runner)
                self.assertTrue(v_ok["passed"], f"Expected pass, got: {v_ok['failures']}")

                # Bug 4: No fork remote -> bundle sets fork_missing=True and NEVER prints upstream push
                b = stage06.render_pr_bundle(state_dir, summary="DCO signed fix.", runner=runner)
                self.assertTrue(b["fork_missing"])
                self.assertIsNone(b["posix_commands"])
                self.assertIsNone(b["powershell_commands"])
                self.assertIn("gh repo fork", b["fork_setup_posix"])
            finally:
                _common.run_cmd(["git", "worktree", "remove", "--force", str(wt_path)], cwd=clone)


if __name__ == "__main__":
    unittest.main()
