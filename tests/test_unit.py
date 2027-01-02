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
        with self.assertRaises(TypeError):
            _common.validate_repo_slug(123)  # type: ignore[arg-type]
        for bad in ("", "no-slash", "a/b/c", "../evil", "-bad/repo", "owner/-bad", "a/.."):
            with self.assertRaises(ValueError):
                _common.validate_repo_slug(bad)

    def test_quote_posix_and_quote_powershell_neutralize_quotes(self) -> None:
        title = "fix: doesn't break when it\u2019; calc.exe; \u2019 runs"
        ps = _common.quote_powershell(title)
        self.assertTrue(ps.startswith("'") and ps.endswith("'"))
        self.assertNotIn("\u2019", ps)
        self.assertIn("doesn''t", ps)
        self.assertIn("it''; calc.exe; ''", ps)

        px = _common.quote_posix("fix: doesn't break")
        self.assertIn("doesn", px)

    def test_parse_github_remote_url(self) -> None:
        self.assertEqual(
            _common.parse_github_remote_url("https://github.com/ggml-org/llama.cpp.git"),
            ("ggml-org", "llama.cpp"),
        )
        self.assertEqual(
            _common.parse_github_remote_url("git@github.com:devuser/llama.cpp.git"),
            ("devuser", "llama.cpp"),
        )
        self.assertIsNone(_common.parse_github_remote_url("https://example.com/a/b"))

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
    def test_load_example_manifest_matches_real_repo_policies(self) -> None:
        entries = stage01.load_manifest(ROOT / "repos.example.json")
        self.assertEqual(len(entries), 40)
        by_slug = {e["slug"]: e for e in entries}
        self.assertEqual(by_slug["open-webui/open-webui"]["default_branch"], "dev")
        self.assertEqual(by_slug["open-webui/open-webui"]["outside_prs_policy"], "maintainer_approval")
        self.assertTrue(by_slug["vllm-project/vllm"]["dco_required"])
        self.assertEqual(by_slug["ggml-org/llama.cpp"]["default_branch"], "master")
        self.assertEqual(by_slug["ggml-org/llama.cpp"]["review_policy"], "no_unsolicited_agent_reviews")
        self.assertEqual(
            by_slug["huggingface/transformers"]["review_policy"], "no_unsolicited_agent_reviews"
        )
        self.assertEqual(by_slug["vllm-project/llm-compressor"]["outside_prs_policy"], "maintainer_approval")
        self.assertTrue(by_slug["intel/auto-round"]["dco_required"])
        self.assertEqual(by_slug["openvinotoolkit/openvino.genai"]["default_branch"], "master")
        self.assertTrue(by_slug["microsoft/onnxruntime-genai"]["cla_required"])
        self.assertEqual(by_slug["guidance-ai/llguidance"]["ecosystem"], "rust")
        self.assertTrue(by_slug["docling-project/docling"]["dco_required"])
        self.assertFalse(by_slug["embeddings-benchmark/mteb"]["dco_required"])
        self.assertEqual(by_slug["AtomicBot-ai/atomic-agent"]["outside_prs_policy"], "restricted")
        self.assertEqual(by_slug["openwaldo/waldo"]["ecosystem"], "go")
        self.assertTrue(by_slug["openwaldo/waldo"]["dco_required"])
        self.assertTrue(by_slug["EleutherAI/gpt-neox"]["cla_required"])
        self.assertTrue(by_slug["NVIDIA/Megatron-LM"]["dco_required"])
        self.assertEqual(by_slug["huggingface/datatrove"]["outside_prs_policy"], "maintainer_approval")
        self.assertEqual(by_slug["odysseus-dev/odysseus"]["default_branch"], "dev")
        self.assertFalse(by_slug["odysseus-dev/odysseus"]["dco_required"])


class TestStage02MergeLikelihoodMining(unittest.TestCase):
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

    def test_merge_likelihood_scoring_allows_repo_10_to_beat_restricted_repo_1(self) -> None:
        clear_cpu_bug = {
            "labels": [{"name": "bug"}, {"name": "good first issue"}],
            "body": "Steps to reproduce:\n\x60\x60\x60python\nparse_cli('--x')\n\x60\x60\x60\nExpected: 1 Actual: 2",
            "comments": [],
        }
        vague_restricted = {
            "labels": [],
            "body": "short",
            "comments": [],
        }
        score_repo10 = stage02.score_candidate(
            10, clear_cpu_bug, ["parser", "cli", "windows"], outside_prs_policy="open"
        )
        score_repo1 = stage02.score_candidate(
            1, vague_restricted, [], outside_prs_policy="restricted"
        )
        self.assertGreater(score_repo10, score_repo1)
        self.assertLessEqual(score_repo10, 100.0)
        self.assertEqual(
            stage02.score_candidate(1, clear_cpu_bug, ["parser"], has_competing_pr=True), 0.0
        )

    def test_mine_uses_server_side_linked_pr_filter_and_skips_pr_list(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            state_dir = Path(tmp) / ".ngng-state"
            _common.write_json_atomic(
                state_dir / "repos.json",
                {
                    "repos": [
                        {
                            "slug": "vllm-project/vllm",
                            "priority": 2,
                            "outside_prs_policy": "open",
                            "ecosystem": "python",
                            "local_path": str(Path(tmp) / "vllm"),
                        }
                    ]
                },
                schema_type="repos",
            )
            calls: list[list[str]] = []

            def fake_runner(argv, cwd, timeout):
                cmd = list(argv)
                calls.append(cmd)
                self.assertEqual(cmd[:3], ["gh", "issue", "list"])
                self.assertIn("--search", cmd)
                self.assertIn("-linked:pr", cmd[cmd.index("--search") + 1])
                data = [
                    {
                        "number": 101,
                        "title": "Fix CLI parser on Windows",
                        "body": "Steps to reproduce:\n\x60\x60\x60\npython cli.py\n\x60\x60\x60",
                        "labels": [{"name": "bug"}],
                        "assignees": [],
                        "url": "https://github.com/vllm-project/vllm/issues/101",
                        "comments": [],
                    }
                ]
                return _common.CommandResult(cmd, 0, json.dumps(data), "")

            out = stage02.mine_cpu_issues(state_dir, runner=fake_runner)
            self.assertEqual(len(calls), 1)
            self.assertEqual(out["summary"]["candidate_count"], 1)
            self.assertIn("score_breakdown", out["candidates"][0])


class TestStage03RealPolicyDetection(unittest.TestCase):
    def test_open_webui_vllm_and_llama_policy_fixtures(self) -> None:
        owui_tpl = (
            "1. DO NOT OPEN A CODE PULL REQUEST unless a maintainer explicitly asked you to.\n"
            "2. Target the \x60dev\x60 branch. PRs targeting \x60main\x60 will be closed.\n"
            "3. Do not delete the Contributor License Agreement section at the bottom.\n"
        )
        sig_owui = stage03.detect_policy_signals("", owui_tpl)
        self.assertTrue(sig_owui["maintainer_approval_required"])
        self.assertTrue(sig_owui["cla_required"])
        self.assertEqual(sig_owui["target_branch"], "dev")

        vllm_contrib = "All commits must include a Signed-off-by line (git commit -s) per DCO."
        sig_vllm = stage03.detect_policy_signals(vllm_contrib, "")
        self.assertTrue(sig_vllm["dco_required"])

        llama_contrib = "If you are a new contributor: Limit your open PRs to 1; Do not submit trivial fixes."
        llama_agents = "Do NOT post unsolicited code reviews on PRs as a third party."
        llama_tpl = (
            "## Requirements\n"
            "<!-- IMPORTANT: Please do NOT delete this section, otherwise your PR may be rejected -->\n"
            "- AI usage disclosure: <!-- mention: YES / NO -->\n"
        )
        sig_llama = stage03.detect_policy_signals(
            llama_contrib, llama_tpl, agents_text=llama_agents, default_branch="master"
        )
        self.assertTrue(sig_llama["no_unsolicited_reviews"])
        self.assertTrue(sig_llama["no_trivial_prs"])
        self.assertTrue(sig_llama["has_mandatory_template_sections"])
        self.assertEqual(sig_llama["target_branch"], "master")

    def test_maintainer_comment_draft_makes_no_false_repro_claim(self) -> None:
        draft = stage03.build_maintainer_comment_draft(
            "open-webui/open-webui", 123, "Fix parser", target_branch="dev"
        )
        self.assertNotIn("reproduced", draft.lower())
        self.assertNotIn("verified a minimal", draft.lower())
        self.assertIn("dev", draft)


class TestStage05And06Helpers(unittest.TestCase):
    def test_parse_numstat_and_mandatory_template_preservation(self) -> None:
        sample = "12\t3\tsrc/parser.py\n-\t-\tassets/logo.png\n"
        stats = stage05.parse_numstat(sample)
        self.assertEqual(stats["file_count"], 2)
        self.assertEqual(stats["binary_files"], ["assets/logo.png"])

        llama_tpl = (
            "## Overview\n\n"
            "## Requirements\n"
            "<!-- IMPORTANT: Please do NOT delete this section, otherwise your PR may be rejected -->\n"
            "- AI usage disclosure: <!-- mention: YES / NO -->\n"
        )
        rendered = stage06.render_pr_body(
            preflight={"policy": {"has_human_agent_markers": False, "pr_template_raw": llama_tpl}},
            session={"issue": {"number": 50, "title": "GGUF fix"}},
            verification={
                "head_sha": "abc1234",
                "diff_stats": {"file_count": 1, "added_lines": 5, "deleted_lines": 1},
                "commands": [
                    {
                        "raw": "python -m unittest",
                        "argv": ["python", "-m", "unittest"],
                        "returncode": 0,
                        "stdout": "",
                        "stderr": "Ran 3 tests in 0.01s\n\nOK",
                        "duration_sec": 0.02,
                    }
                ],
                "environment": {"os": "Windows 11", "python_version": "3.12.10"},
                "gpu_ci_not_run_locally": "CUDA CI not run locally.",
            },
        )
        self.assertIn("Please do NOT delete this section", rendered)
        self.assertIn("AI usage disclosure", rendered)
        self.assertIn("Ran 3 tests in 0.01s", rendered)

    def test_cli_subcommands_use_scout_not_triage(self) -> None:
        parser = ngng.build_parser()
        for argv in (
            ["sync", "--manifest", "repos.example.json"],
            ["mine", "--limit", "10"],
            ["preflight", "--repo", "ggml-org/llama.cpp", "--issue", "42", "--skip-gh"],
            ["scaffold", "--prefix", "fix"],
            ["verify", "--lane", "2", "--cmd", "python -m unittest"],
            ["bundle", "--summary", "Minimal fix"],
            ["scout", "--top", "3"],
        ):
            ns = parser.parse_args(argv)
            self.assertEqual(ns.command, argv[0])


if __name__ == "__main__":
    unittest.main()
