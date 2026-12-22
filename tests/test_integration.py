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
    contributing_md: str = "# Contributing\nRun unit tests before submitting.\n",
    pr_template_md: str = "## Checklist\n- [ ] Added unit test\n",
) -> Path:
    """Create a real bare origin + local clone with a sample Python module and test."""
    bare = base_dir / f"{repo_name}.git"
    clone = base_dir / repo_name
    _git(base_dir, "init", "--bare", str(bare))
    _git(base_dir, "clone", str(bare), str(clone))
    _git(clone, "checkout", "-B", "main")
    _git(clone, "config", "user.name", "Test Contributor")
    _git(clone, "config", "user.email", "test@example.com")

    (clone / "CONTRIBUTING.md").write_text(contributing_md, encoding="utf-8")
    gh_dir = clone / ".github"
    gh_dir.mkdir(parents=True, exist_ok=True)
    (gh_dir / "PULL_REQUEST_TEMPLATE.md").write_text(pr_template_md, encoding="utf-8")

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
    _git(clone, "push", "-u", "origin", "main")
    return clone


def _make_hybrid_runner(
    issues_by_repo: dict[str, list[dict[str, Any]]],
    prs_by_repo: dict[str, list[dict[str, Any]]],
) -> _common.CommandRunner:
    """Delegate real git/python calls to run_cmd while mocking gh queries deterministically."""

    def runner(argv, cwd, timeout):
        cmd = list(argv)
        if cmd and cmd[0] == "gh":
            repo = cmd[cmd.index("--repo") + 1]
            if cmd[1:3] == ["issue", "list"]:
                return _common.CommandResult(cmd, 0, json.dumps(issues_by_repo.get(repo, [])), "")
            if cmd[1:3] == ["pr", "list"]:
                return _common.CommandResult(cmd, 0, json.dumps(prs_by_repo.get(repo, [])), "")
            return _common.CommandResult(cmd, 1, "", "Unexpected gh subcommand")
        return _common.run_cmd(cmd, cwd=cwd, timeout=timeout)

    return runner


class TestEndToEndPipeline(unittest.TestCase):
    def test_full_six_stage_pipeline_standard_template(self) -> None:
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            root = Path(tmp)
            repos_root = root / "repos"
            repos_root.mkdir()
            wt_root = root / "worktrees"
            state_dir = root / ".ngng-state"

            clone = _create_temp_git_repo(repos_root, "demo-repo")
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
                            "title": "Parser rejects whitespace around port string",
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

            # Stage 1: sync
            s1 = stage01.sync_repos(manifest, repos_root, state_dir, pull=True, runner=runner)
            self.assertEqual(s1["repos"][0]["status"], "clean")
            self.assertTrue(s1["repos"][0]["pulled"])

            # Stage 2: mine
            s2 = stage02.mine_cpu_issues(state_dir, runner=runner)
            self.assertEqual(s2["summary"]["candidate_count"], 1)

            # Stage 3: preflight
            s3 = stage03.preflight_policy(state_dir, runner=runner)
            self.assertEqual(s3["verdict"], "GO")

            # Stage 4: scaffold
            s4 = stage04.scaffold_worktree(state_dir, worktree_root=wt_root, runner=runner)
            wt_path = Path(s4["worktree_path"])
            try:
                self.assertTrue(wt_path.is_dir())
                self.assertTrue(s4["branch"].startswith("fix/42-"))

                # Apply minimal fix + regression test inside the isolated worktree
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

                # Stage 5: verify
                cmd = f'"{sys.executable}" -m unittest test_parser.py -v'
                s5 = stage05.verify_patch(state_dir, commands=[cmd], runner=runner)
                self.assertTrue(s5["passed"], f"Verification failed: {s5['failures']}")
                self.assertEqual(s5["diff_stats"]["file_count"], 2)

                # Stage 6: bundle
                s6 = stage06.render_pr_bundle(
                    state_dir,
                    summary="Strip leading/trailing whitespace in parse_port and add regression test.",
                )
                pr_body = Path(s6["pr_body_path"]).read_text(encoding="utf-8")
                self.assertIn("Fixes #42", pr_body)
                self.assertIn("CUDA CI jobs not run locally (CPU-only host).", pr_body)
                self.assertIn("- [ ] Added unit test", pr_body)
                self.assertIn("git -C", s6["push_command"])
                self.assertIn("gh pr create", s6["pr_create_command"])
            finally:
                _common.run_cmd(["git", "worktree", "remove", "--force", str(wt_path)], cwd=clone)

    def test_human_agent_template_and_triage_shortcut(self) -> None:
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            root = Path(tmp)
            repos_root = root / "repos"
            repos_root.mkdir()
            wt_root = root / "worktrees"
            state_dir = root / ".ngng-state"

            tpl = (
                "HUMAN:\n"
                "Leave this human section completely untouched.\n\n"
                "AGENT:\n"
                "Replace only this agent section.\n"
            )
            clone = _create_temp_git_repo(repos_root, "openhands-demo", pr_template_md=tpl)
            manifest = root / "repos.json"
            manifest.write_text(
                json.dumps(
                    {
                        "schema_version": "1.0",
                        "repos": [
                            {
                                "slug": "OpenHands/openhands-demo",
                                "local_dir": "openhands-demo",
                                "priority": 2,
                                "default_branch": "main",
                                "ecosystem": "python",
                                "gpu_ci_note": "Docker CI deferred to GitHub Actions.",
                            }
                        ],
                    }
                ),
                encoding="utf-8",
            )
            runner = _make_hybrid_runner(
                issues_by_repo={
                    "OpenHands/openhands-demo": [
                        {
                            "number": 7,
                            "title": "CLI parser bug on Windows",
                            "body": "Steps to reproduce:\n\x60\x60\x60\nparse_port('0')\n\x60\x60\x60",
                            "labels": [{"name": "bug"}],
                            "assignees": [],
                            "url": "https://github.com/OpenHands/openhands-demo/issues/7",
                            "comments": [],
                        }
                    ]
                },
                prs_by_repo={"OpenHands/openhands-demo": []},
            )

            triage = ngng.run_triage(manifest, repos_root, state_dir, top=1, runner=runner)
            self.assertEqual(triage["preflight_results"][0]["verdict"], "GO")

            s4 = stage04.scaffold_worktree(state_dir, worktree_root=wt_root, runner=runner)
            wt_path = Path(s4["worktree_path"])
            try:
                (wt_path / "parser.py").write_text(
                    "def parse_port(val: str) -> int:\n    return int(val.strip())\n",
                    encoding="utf-8",
                )
                s5 = stage05.verify_patch(
                    state_dir,
                    commands=[f'"{sys.executable}" -m unittest test_parser.py'],
                    runner=runner,
                )
                self.assertTrue(s5["passed"])
                s6 = stage06.render_pr_bundle(state_dir, summary="Fixed CLI parser.")
                body = s6["body"]
                self.assertIn("Leave this human section completely untouched.", body)
                self.assertIn("Fixed CLI parser.", body)
                self.assertIn("Fixes #7", body)
            finally:
                _common.run_cmd(["git", "worktree", "remove", "--force", str(wt_path)], cwd=clone)

    def test_comment_first_and_skip_block_scaffold(self) -> None:
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            root = Path(tmp)
            repos_root = root / "repos"
            repos_root.mkdir()
            state_dir = root / ".ngng-state"

            _create_temp_git_repo(
                repos_root,
                "strict-repo",
                contributing_md=(
                    "Please request approval before submitting a PR. "
                    "Do not submit unsolicited pull requests."
                ),
            )
            manifest = root / "repos.json"
            manifest.write_text(
                json.dumps(
                    {
                        "schema_version": "1.0",
                        "repos": [
                            {
                                "slug": "strict-org/strict-repo",
                                "local_dir": "strict-repo",
                                "priority": 5,
                                "default_branch": "main",
                                "ecosystem": "python",
                                "gpu_ci_note": "GPU CI not run locally.",
                            }
                        ],
                    }
                ),
                encoding="utf-8",
            )
            runner_comment = _make_hybrid_runner(
                issues_by_repo={}, prs_by_repo={"strict-org/strict-repo": []}
            )
            stage01.sync_repos(manifest, repos_root, state_dir, runner=runner_comment)

            # COMMENT_FIRST case
            pf_comment = stage03.preflight_policy(
                state_dir,
                repo_slug="strict-org/strict-repo",
                issue_number=99,
                issue_title="Config flag bug",
                runner=runner_comment,
            )
            self.assertEqual(pf_comment["verdict"], "COMMENT_FIRST")
            self.assertIsNotNone(pf_comment["maintainer_comment_draft"])
            with self.assertRaises(_common.PolicyGateError):
                stage04.scaffold_worktree(state_dir, worktree_root=root / "wt", runner=runner_comment)

            # SKIP case (competing PR touching same file)
            runner_skip = _make_hybrid_runner(
                issues_by_repo={},
                prs_by_repo={
                    "strict-org/strict-repo": [
                        {
                            "number": 555,
                            "title": "Unrelated title",
                            "body": "Refactors parser",
                            "files": [{"path": "parser.py"}],
                        }
                    ]
                },
            )
            pf_skip = stage03.preflight_policy(
                state_dir,
                repo_slug="strict-org/strict-repo",
                issue_number=99,
                issue_title="Config flag bug",
                target_files=["parser.py"],
                runner=runner_skip,
            )
            self.assertEqual(pf_skip["verdict"], "SKIP")
            with self.assertRaises(_common.PolicyGateError):
                stage04.scaffold_worktree(state_dir, worktree_root=root / "wt", runner=runner_skip)


if __name__ == "__main__":
    unittest.main()
