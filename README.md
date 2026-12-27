<p align="center"><img src="assets/logo.png" alt="No GPU, No Gatekeepers" width="180" /></p>

# No GPU, No Gatekeepers

**Ship real, CPU-verified PRs, bug repros, PR reviews, and docs to open-weights AI infrastructure — from any ordinary laptop.**

This repository packages a disciplined **3-lane CPU-only contributor workflow** (`SKILL.md` + `AGENTS.md`) backed by a **zero-dependency, 6-stage sequential Python CLI pipeline** (`scripts/ngng.py` + `repos.example.json`) and 5 stdlib test suites.

> **Installation note:** The manual workflow works from `SKILL.md` or `AGENTS.md` alone. To use the automated 6-stage CLI, copy the full package (`SKILL.md`, `scripts/`, and `repos.example.json`) into your workspace.

---

## Quickstart (Pure Stdlib, Zero `pip install`)

```bash
cp repos.example.json repos.json

# Lane 1 shortcut: sync -> mine (-linked:pr, merge-likelihood ranked) -> preflight until 3 are GO
python scripts/ngng.py scout --manifest repos.json --repos-root .. --top 3

# Fetch upstream and scaffold an isolated external git worktree (only when verdict is GO)
python scripts/ngng.py scaffold --candidate 1 --prefix fix  # pick #1, #2, or #3 from scout

# Implement failing test + minimal fix in the worktree, commit (use git commit -s for DCO repos like vllm)
python scripts/ngng.py verify --lane 1 --cmd "python -m pytest tests/test_target.py"

# Re-verify commit, render .ngng-state/pr_body.md, and print safe POSIX + PowerShell fork commands
python scripts/ngng.py bundle --summary "Minimal CPU-verified fix with regression test."
```

---

## Merge-Likelihood Ranking & Real Repo Policy Overrides

Candidates are ranked 0–100 by **likelihood of merging**: (1) no linked/competing open PR (`-linked:pr` server-side + targeted per-issue PR search), (2) outside PRs welcome policy, (3) CPU reproducibility & clarity, plus a small 1–10 tie-breaker so all 24 repos can win on merit.

Repo-specific `CONTRIBUTING.md` / `AGENTS.md` rules always override generic lanes:
- `open-webui/open-webui`: targets `dev` (PRs to `main` are closed); maintainer request required (`COMMENT_FIRST`); preserve CLA section.
- `vllm-project/vllm`: DCO required (`git commit -s` / `Signed-off-by:`), verified by Stage 5 & Stage 6; pure-agent PRs are not allowed, and agents must run its `/pr-checklist` skill first.
- `ggml-org/llama.cpp`: targets `master`; bans trivial/one-off PRs and **unsolicited third-party PR reviews**; preserves `Requirements` + AI usage disclosure; fully autonomous agents must not contribute.
- `huggingface/transformers`: restricts PRs to `contributions-welcome`/maintainer request and asks not to post long agent-written reviews on others' PRs.
- `OpenHands/OpenHands`: the linked issue must carry `ready-for-dev`; preserves the `HUMAN:` section.
- `vllm-project/llm-compressor`: wait for a maintainer to assign the issue; agent PRs open as drafts, and only the human author writes the Summary, posts the review attestation and marks them ready.
- `intel/auto-round`: sign-off with a real name (no pseudonyms).
- `openvinotoolkit/openvino.genai`: targets `master`; disclose AI use in the PR, and no AI-generated replies to reviewers.
- `microsoft/onnxruntime-genai`, `EleutherAI/lm-evaluation-harness`, `open-compass/opencompass`: CLA required.
- `docling-project/docling`: DCO required; raise an issue before a bug fix.
- `embeddings-benchmark/mteb`: PR descriptions of at most 2,000 characters; no issue-then-PR.
- `AtomicBot-ai/atomic-agent`: outside PRs wait for weeks; comment on the issue first.
- `openwaldo/waldo`: DCO required; open an issue before a large or cross-domain change.

All 24 repos, with branches and rules, are in the [SKILL.md table](./SKILL.md) and [`repos.example.json`](./repos.example.json).

---

## Running All 5 Test Suites & Linter

```bash
python -m unittest discover -s tests -v
ruff check scripts tests
```

---

## Hard Rules (Zero AI Slop)

- **Reproduce first, minimal diff second:** `--lane 1` enforces <=5 files / <=250 lines; `--lane 2` enforces <=2 files / <=50 lines.
- **Strictly CPU-verified, tamper-checked:** Stage 5 requires >=1 `--cmd`, clean working tree, and `HEAD != base_sha`; Stage 6 re-verifies `HEAD` and diff before writing `pr_body.md`.
- **Human-in-the-loop always:** Scripts never run `git push`, `gh pr create`, or `gh issue comment` automatically, and refuse to print a push command that targets upstream.

## License

[MITNC-1.1 (MIT + No Capture)](./LICENSE)
