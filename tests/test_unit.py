"""Unit tests covering _common, stages 01-06, and ngng CLI argument parsing."""

from __future__ import annotations

import importlib
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import _common

stage01 = importlib.import_module("01_sync_repos")
stage02 = importlib.import_module("02_mine_cpu_issues")
stage03 = importlib.import_module("03_preflight_policy")
stage05 = importlib.import_module("05_verify_patch")
stage06 = importlib.import_module("06_render_pr_bundle")
ngng = importlib.import_module("ngng")


class TestCommonHelpers(unittest.TestCase):
    def test_atomic_json_roundtrip_and_schema_validation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "state.json"
            _common.write_json_atomic(path, {"repos": [1, 2, 3]}, schema_type="repos")
            loaded = _common.read_json_state(
                path, expected_schema_type="repos", required_keys=("repos",)
            )
            self.assertEqual(loaded["repos"], [1, 2, 3])
            self.assertEqual(loaded["schema_version"], _common.SCHEMA_VERSION)
            self.assertEqual(loaded["schema_type"], "repos")

            with self.assertRaises(_common.StateError):
                _common.read_json_state(path, expected_schema_type="candidates")
            with self.assertRaises(_common.StateError):
                _common.read_json_state(path, required_keys=("missing_key",))

    def test_validate_repo_slug(self) -> None:
        self.assertEqual(_common.validate_repo_slug("ggml-org/llama.cpp"), "ggml-org/llama.cpp")
        for bad in ("", "no-slash", "a/b/c", "../evil", "-bad/repo", "owner/-bad", "a/.."):
            with self.assertRaises(ValueError):
                _common.validate_repo_slug(bad)

    def test_secret_and_local_path_scanner(self) -> None:
        sample = "\n".join(
            [
                "normal code line = 42",
                "token = ghp_" + "A1b2C3d4E5f6G7h8I9j0K1L2",
                "fine = github_pat_" + "aBcDeFgHiJkLmNoPqRsTuVwXyZ1234",
                "openai = sk-proj-" + "1234567890abcdefghijklmno",
                "aws = AKIAIOSFODNN7EXAMPLE",
                "-----BEGIN RSA PRIVATE KEY-----",
                "Authorization: Bearer " + "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9abc",
                r"path = C:\Users\Alice\Desktop\repo",
                "mac = /Users/alice/projects/foo",
                "linux = /home/alice/work/bar",
            ]
        )
        findings = _common.scan_text_for_leaks(sample)
        kinds = {f.kind for f in findings}
        self.assertEqual(
            kinds,
            {
                "github_classic_pat",
                "github_fine_grained_pat",
                "api_secret_key",
                "aws_access_key_id",
                "private_key_block",
                "bearer_token",
                "windows_user_path",
                "macos_user_path",
                "linux_user_path",
            },
        )
        for f in findings:
            self.assertIn("[REDACTED]", f.redacted_match)

    def test_detect_toolchains_custom_which(self) -> None:
        found = _common.detect_toolchains(
            which_fn=lambda name: f"/usr/bin/{name}" if name != "go" else None
        )
        self.assertEqual(found["git"], "/usr/bin/git")
        self.assertIsNone(found["go"])
        self.assertIsNotNone(found["python"])


class TestStage01Manifest(unittest.TestCase):
    def test_load_example_manifest_has_10_ranked_repos(self) -> None:
        entries = stage01.load_manifest(ROOT / "repos.example.json")
        self.assertEqual(len(entries), 10)
        self.assertEqual(entries[0]["slug"], "ggml-org/llama.cpp")
        self.assertEqual([e["priority"] for e in entries], list(range(1, 11)))


class TestStage02Mining(unittest.TestCase):
    def test_classify_gpu_only_filters_cuda_but_keeps_cpu_fallback(self) -> None:
        is_gpu, gpu_hits, _ = stage02.classify_gpu_only(
            "CUDA OOM on H100 with FlashAttention",
            "Crashes in nvcc kernel when VRAM > 80GB",
            ["bug"],
        )
        self.assertTrue(is_gpu)
        self.assertTrue(len(gpu_hits) >= 2)

        is_gpu_fallback, _, cpu_hits = stage02.classify_gpu_only(
            "CPU fallback broken when CUDA is unavailable",
            "Running cpu-only parser fails with KeyError on Windows path.",
            ["bug"],
        )
        self.assertFalse(is_gpu_fallback)
        self.assertIn("cpu fallback", cpu_hits)

    def test_find_competing_prs_exact_issue_number_boundary(self) -> None:
        prs = [
            {"number": 10, "title": "Fix #1234", "body": ""},
            {"number": 11, "title": "Fixes #123", "body": ""},
            {"number": 12, "title": "Other", "body": "Closes #123 and #99"},
        ]
        self.assertEqual(stage02.find_competing_prs(123, prs), [11, 12])
        self.assertEqual(stage02.find_competing_prs(12, prs), [])

    def test_score_candidate_deterministic_and_signal_sensitive(self) -> None:
        base_issue = {
            "labels": [{"name": "bug"}, {"name": "good first issue"}],
            "body": "Steps to reproduce:\n\x60\x60\x60python\nprint(1)\n\x60\x60\x60\nExpected: 1 Actual: 2",
            "comments": [],
        }
        high_prio = stage02.score_candidate(1, base_issue, ["parser", "windows"])
        low_prio = stage02.score_candidate(10, base_issue, ["parser", "windows"])
        self.assertGreater(high_prio, low_prio)
        self.assertEqual(high_prio, stage02.score_candidate(1, base_issue, ["parser", "windows"]))


class TestStage03Policy(unittest.TestCase):
    def test_detect_policy_signals(self) -> None:
        contrib = (
            "Please sign our Contributor License Agreement (CLA) and use git commit -s "
            "for DCO. Wait for a maintainer approval before opening a pull request."
        )
        tpl = "HUMAN:\nDescribe why\n\nAGENT:\nDescribe verification\n"
        signals = stage03.detect_policy_signals(contrib, tpl)
        self.assertTrue(signals["cla_required"])
        self.assertTrue(signals["dco_required"])
        self.assertTrue(signals["maintainer_approval_required"])
        self.assertTrue(signals["has_human_agent_markers"])


class TestStage05DiffStats(unittest.TestCase):
    def test_parse_numstat_counts_lines_and_binaries(self) -> None:
        sample = "12\t3\tsrc/parser.py\n-\t-\tassets/logo.png\n5\t0\ttests/test_parser.py\n"
        stats = stage05.parse_numstat(sample)
        self.assertEqual(stats["file_count"], 3)
        self.assertEqual(stats["added_lines"], 17)
        self.assertEqual(stats["deleted_lines"], 3)
        self.assertEqual(stats["total_changed_lines"], 20)
        self.assertEqual(stats["binary_files"], ["assets/logo.png"])


class TestStage06Rendering(unittest.TestCase):
    def test_human_agent_template_preserves_human_section(self) -> None:
        preflight = {
            "policy": {
                "has_human_agent_markers": True,
                "pr_template_raw": (
                    "HUMAN:\n<!-- Human fills this in -->\nDo not touch this line.\n\n"
                    "AGENT:\n<!-- Agent fills this in -->\n"
                ),
            }
        }
        session = {
            "repo": "OpenHands/OpenHands",
            "branch": "fix/21002-ingress-port",
            "worktree_path": "/tmp/wt",
            "issue": {"number": 21002, "title": "Ingress port zero handling"},
        }
        verification = {
            "passed": True,
            "head_sha": "abc1234",
            "diff_stats": {"file_count": 1, "added_lines": 5, "deleted_lines": 2},
            "commands": [
                {
                    "raw": "pytest tests/test_port.py",
                    "argv": ["pytest", "tests/test_port.py"],
                    "returncode": 0,
                    "stdout": "1 passed in 0.12s",
                    "duration_sec": 0.12,
                }
            ],
            "environment": {"os": "Windows 11", "python_version": "3.12.10"},
            "gpu_ci_not_run_locally": "Full Docker CI deferred to GitHub Actions.",
        }
        rendered = stage06.render_pr_body(preflight, session, verification)
        self.assertIn("<!-- Human fills this in -->\nDo not touch this line.", rendered)
        self.assertIn("Fixes #21002", rendered)
        self.assertIn("1 passed in 0.12s", rendered)
        self.assertIn("Full Docker CI deferred to GitHub Actions.", rendered)


class TestNgngCliParser(unittest.TestCase):
    def test_all_subcommands_parse_cleanly(self) -> None:
        parser = ngng.build_parser()
        for argv in (
            ["sync", "--manifest", "repos.example.json"],
            ["mine", "--limit", "10"],
            ["preflight", "--repo", "ggml-org/llama.cpp", "--issue", "42", "--skip-gh"],
            ["scaffold", "--prefix", "fix"],
            ["verify", "--max-files", "3", "--max-lines", "100"],
            ["bundle", "--summary", "Minimal fix"],
            ["triage", "--top", "2"],
        ):
            ns = parser.parse_args(argv)
            self.assertEqual(ns.command, argv[0])

    def test_stage02_json_parsing_with_mock_runner(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            state_dir = Path(tmp) / ".ngng-state"
            _common.write_json_atomic(
                state_dir / "repos.json",
                {
                    "repos": [
                        {
                            "slug": "ggml-org/llama.cpp",
                            "priority": 1,
                            "ecosystem": "cpp",
                            "local_path": str(Path(tmp) / "llama.cpp"),
                        }
                    ]
                },
                schema_type="repos",
            )

            def fake_runner(argv, cwd, timeout):
                if argv[:3] == ["gh", "issue", "list"]:
                    data = [
                        {
                            "number": 101,
                            "title": "Fix GGUF metadata parser crash",
                            "body": "Steps to reproduce:\n\x60\x60\x60\npython parse.py\n\x60\x60\x60",
                            "labels": [{"name": "bug"}],
                            "assignees": [],
                            "url": "https://github.com/ggml-org/llama.cpp/issues/101",
                            "comments": [],
                        },
                        {
                            "number": 102,
                            "title": "CUDA kernel crash on H100",
                            "body": "nvcc cublas error with VRAM overflow",
                            "labels": [{"name": "bug"}],
                            "assignees": [],
                            "url": "https://github.com/ggml-org/llama.cpp/issues/102",
                            "comments": [],
                        },
                    ]
                    return _common.CommandResult(list(argv), 0, json.dumps(data), "")
                return _common.CommandResult(list(argv), 0, "[]", "")

            out = stage02.mine_cpu_issues(state_dir, runner=fake_runner)
            self.assertEqual(out["summary"]["candidate_count"], 1)
            self.assertEqual(out["candidates"][0]["number"], 101)
            self.assertEqual(out["summary"]["filtered_count"], 1)


if __name__ == "__main__":
    unittest.main()
