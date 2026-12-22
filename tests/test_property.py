"""Pure-stdlib seeded property-based tests (seed 20261222, >= 120 trials each)."""

from __future__ import annotations

import importlib
import random
import string
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import _common

stage02 = importlib.import_module("02_mine_cpu_issues")

SEED = 20261222
TRIALS = 150


class TestPropertyInvariants(unittest.TestCase):
    def test_sanitize_slug_and_branch_invariants(self) -> None:
        rng = random.Random(SEED)
        alphabet = (
            string.ascii_letters
            + string.digits
            + " -_./\\;:|$"
            + "\x60'\"<>?!@#%^&*()[]{}\t\n\r\x00"
            + "éü日本語🔥"
        )
        shell_meta = set(";$|&\x60'\"<>()[]{}*?\\ \t\n\r")

        for _ in range(TRIALS):
            length = rng.randint(0, 90)
            raw = "".join(rng.choice(alphabet) for _ in range(length))
            slug = _common.sanitize_slug(raw)

            self.assertTrue(len(slug) >= 1)
            self.assertFalse(slug.startswith("-"))
            self.assertFalse(slug.endswith("-"))
            self.assertNotIn("..", slug)
            self.assertFalse(any(ch in shell_meta or ord(ch) < 32 for ch in slug))
            self.assertEqual(_common.sanitize_slug(slug), slug)

            issue_num = rng.randint(1, 999999)
            branch = _common.sanitize_branch_name(issue_num, raw, prefix=raw[:10])
            self.assertTrue(_common.is_safe_git_branch(branch), f"Unsafe branch: {branch!r}")
            self.assertFalse(any(ch in shell_meta or ord(ch) < 32 for ch in branch))

    def test_powershell_and_posix_quoting_invariants(self) -> None:
        rng = random.Random(SEED + 10)
        alphabet = (
            string.ascii_letters
            + string.digits
            + " ;|&$()[]{}\"'\\\x60\u2018\u2019\u201a\u201b\t\n\r"
        )
        for _ in range(TRIALS):
            raw = "".join(rng.choice(alphabet) for _ in range(rng.randint(0, 80)))
            ps = _common.quote_powershell(raw)
            self.assertTrue(ps.startswith("'") and ps.endswith("'"))
            for bad_q in _common.POWERSHELL_TYPOGRAPHIC_QUOTES:
                self.assertNotIn(bad_q, ps)
            inner = ps[1:-1]
            self.assertEqual(len(inner.replace("''", "")) - len(inner.replace("'", "")), 0)

            px = _common.quote_posix(raw)
            self.assertNotIn("\n", px)
            self.assertNotIn("\r", px)

    def test_path_containment_invariants(self) -> None:
        rng = random.Random(SEED + 1)
        safe_chars = string.ascii_lowercase + string.digits + "_-"

        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp).resolve()
            for _ in range(120):
                depth = rng.randint(1, 4)
                parts = [
                    "".join(rng.choice(safe_chars) for _ in range(rng.randint(1, 10)))
                    for _ in range(depth)
                ]
                rel = "/".join(parts)
                resolved = _common.resolve_contained_path(base, rel)
                resolved.relative_to(base)

            bad_templates = [
                "../{a}",
                "../../{a}/{b}",
                "{a}/../../{b}",
                "..\\..\\{a}",
                "C:\\Users\\{a}",
                "/{a}/{b}",
                "\\\\server\\share\\{a}",
                "{a}\x00{b}",
            ]
            for _ in range(120):
                a = "".join(rng.choice(safe_chars) for _ in range(5))
                b = "".join(rng.choice(safe_chars) for _ in range(5))
                payload = rng.choice(bad_templates).format(a=a, b=b)
                with self.assertRaises(_common.PathTraversalError, msg=f"Accepted {payload!r}"):
                    _common.resolve_contained_path(base, payload)

    def test_scoring_determinism_bounds_and_monotonicity(self) -> None:
        rng = random.Random(SEED + 2)
        cpu_pool = list(stage02.CPU_SIGNAL_KEYWORDS)

        for _ in range(TRIALS):
            p_high = rng.randint(1, 5)
            p_low = rng.randint(p_high, 10)
            body = "x" * rng.randint(10, 120)
            issue = {"labels": [], "body": body, "comments": []}
            base_signals = rng.sample(cpu_pool, k=rng.randint(0, 2))
            extra_signals = list(set(base_signals + rng.sample(cpu_pool, k=2)))

            s_open = stage02.score_candidate(p_low, issue, base_signals, outside_prs_policy="open")
            s_maint = stage02.score_candidate(
                p_low, issue, base_signals, outside_prs_policy="maintainer_approval"
            )
            self.assertGreaterEqual(s_open, s_maint)
            self.assertTrue(0.0 <= s_open <= 100.0)
            self.assertTrue(0.0 <= s_maint <= 100.0)

            s_high = stage02.score_candidate(p_high, issue, base_signals, outside_prs_policy="open")
            self.assertGreaterEqual(s_high, s_open)

            s_more_signals = stage02.score_candidate(
                p_high, issue, extra_signals, outside_prs_policy="open"
            )
            self.assertGreaterEqual(s_more_signals, s_high)
            self.assertEqual(
                s_high,
                stage02.score_candidate(p_high, issue, base_signals, outside_prs_policy="open"),
            )

    def test_secret_scanner_recall_and_benign_precision(self) -> None:
        rng = random.Random(SEED + 3)
        alnum = string.ascii_letters + string.digits
        upper_alnum = string.ascii_uppercase + string.digits

        for _ in range(120):
            ghp = "ghp_" + "".join(rng.choice(alnum) for _ in range(rng.randint(24, 36)))
            pat = "github_pat_" + "".join(rng.choice(alnum + "_") for _ in range(rng.randint(24, 40)))
            sk = "sk-" + "".join(rng.choice(alnum + "_-") for _ in range(rng.randint(24, 36)))
            aws = "AKIA" + "".join(rng.choice(upper_alnum) for _ in range(16))
            user = "".join(rng.choice(string.ascii_lowercase) for _ in range(rng.randint(3, 10)))
            win_path = f"C:\\Users\\{user}\\project\\file.py"
            lin_path = f"/home/{user}/repo/main.py"

            for payload, expected_kind in (
                (ghp, "github_classic_pat"),
                (pat, "github_fine_grained_pat"),
                (sk, "api_secret_key"),
                (aws, "aws_access_key_id"),
                (win_path, "windows_user_path"),
                (lin_path, "linux_user_path"),
            ):
                findings = _common.scan_text_for_leaks(payload)
                kinds = {f.kind for f in findings}
                self.assertIn(expected_kind, kinds, f"Missed {expected_kind} in {payload!r}")

        hex_chars = "0123456789abcdef"
        for _ in range(120):
            sha = "".join(rng.choice(hex_chars) for _ in range(40))
            ident = "func_" + "".join(rng.choice(string.ascii_lowercase + "_") for _ in range(12))
            rel_path = f"src/{ident}/module_{rng.randint(1, 99)}.py"
            benign = f"commit {sha}\ndef {ident}(x: int) -> str:\n    return '{rel_path}'\n"
            self.assertEqual(_common.scan_text_for_leaks(benign), [])

    def test_json_state_roundtrip_unicode_payloads(self) -> None:
        rng = random.Random(SEED + 4)
        unicode_chars = string.ascii_letters + string.digits + " _-éöü日本語кириллица"

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "roundtrip.json"
            for i in range(120):
                val = "".join(rng.choice(unicode_chars) for _ in range(rng.randint(1, 40)))
                payload = {
                    "index": i,
                    "nested": {"text": val, "items": [val, i, True, None]},
                }
                _common.write_json_atomic(path, payload, schema_type="test_schema")
                loaded = _common.read_json_state(
                    path, expected_schema_type="test_schema", required_keys=("index", "nested")
                )
                self.assertEqual(loaded["index"], i)
                self.assertEqual(loaded["nested"], payload["nested"])


if __name__ == "__main__":
    unittest.main()
