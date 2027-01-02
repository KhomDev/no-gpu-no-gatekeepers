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

Candidates are ranked 0–100 by **likelihood of merging**: (1) no linked/competing open PR (`-linked:pr` server-side + targeted per-issue PR search), (2) outside PRs welcome policy, (3) CPU reproducibility & clarity, plus a small 1–10 tie-breaker so all 40 repos can win on merit.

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
- `EleutherAI/gpt-neox`: CLA required (CLA bot); new features need a proposal issue first.
- `huggingface/trl`: first-time contributors must open an issue and get it assigned before a PR; fill in the AI writing disclosure.
- `huggingface/datatrove`: open an issue and wait for `/datatrove-triage approved @you` before a PR; reviews come in batches every 4-6 weeks.
- `NVIDIA/Megatron-LM`, `NVIDIA-NeMo/Curator`: DCO sign-off plus signed commits (`-s -S`). `NVIDIA-NeMo/RL`, `NVIDIA-NeMo/Automodel`, `NVIDIA-NeMo/Nemotron`: DCO sign-off.
- `marin-community/marin`: no typo fixes, stylistic rewrites or one-shot agent PRs.
- `odysseus-dev/odysseus`: targets `dev`; coding agents must open an issue before the PR; every PR links an issue, and UI changes need screenshots.

All 40 repos, with branches and rules, are in the [SKILL.md table](./SKILL.md) and [`repos.example.json`](./repos.example.json).

---

## Fully Open Labs (added 2027-01-01)

15 repos from labs that publish weights, training code, data and research were added after checking merged PRs from 2026-07-05 to 2027-01-01. GitHub reports most Ai2 and NVIDIA staff as `CONTRIBUTOR` because their org membership is private, so an author counted as outside only if the association was `CONTRIBUTOR`, `FIRST_TIME_CONTRIBUTOR` or `NONE`, the author was not a public org member or bot, the profile did not name the lab, and the author had at most 4 merged PRs in that window. The counts are therefore conservative.

| Repository | Lab | Merged PRs (180 d) | Likely outside PRs / authors | CONTRIBUTING.md | CLA / DCO |
| --- | --- | --- | --- | --- | --- |
| `allenai/Olmo-core` | Ai2 | 131 | 14 / 11 | yes | none |
| `allenai/open-instruct` | Ai2 | 230 | 20 / 16 | yes | none |
| `allenai/olmo-eval` | Ai2 | 228 | 8 / 7 | yes | none |
| `allenai/reward-bench` | Ai2 | 17 | 9 / 8 | no (CLAUDE.md) | none |
| `EleutherAI/gpt-neox` | EleutherAI | 110 | 18 / 11 | yes | CLA |
| `huggingface/trl` | Hugging Face | 1646 | 81 / 60 | yes | none |
| `huggingface/datatrove` | Hugging Face | 58 | 14 / 9 | yes | none |
| `huggingface/lighteval` | Hugging Face | 13 | 4 / 3 | no | none |
| `huggingface/nanotron` | Hugging Face | 5 | 1 / 1 | yes | none |
| `marin-community/marin` | Stanford Marin | 3431 | 37 / 24 | yes (docs/dev-guide) | none |
| `NVIDIA/Megatron-LM` | NVIDIA | 2092 | 184 / 126 | yes (docs site) | DCO + signed commits |
| `NVIDIA-NeMo/Curator` | NVIDIA | 322 | 36 / 26 | yes | DCO + signed commits |
| `NVIDIA-NeMo/RL` | NVIDIA | 1265 | 70 / 46 | yes | DCO |
| `NVIDIA-NeMo/Automodel` | NVIDIA | 1548 | 167 / 112 | yes | DCO |
| `NVIDIA-NeMo/Nemotron` | NVIDIA | 74 | 13 / 9 | yes | DCO |

`EleutherAI/lm-evaluation-harness` (148 merged, most from outside authors) was already in the list.

Checked but not added:
- No merged PRs in the last 180 days: `allenai/OLMo`, `allenai/dolma`, `allenai/olmes`, `allenai/olmocr`, `allenai/molmo`, `allenai/OLMoE`, `EleutherAI/pythia`, `mlfoundations/dclm` (DataComp-LM, last merged 2025-09-09), `apple/axlearn`.
- `apple/corenet` (OpenELM): its only merge in the window was an org housekeeping bot PR, and its guide says development plans are limited.
- `huggingface/open-r1`: README says it is no longer maintained and new PRs won't be reviewed.
- `huggingface/smollm`, `huggingface/alignment-handbook`: only bot or member merges in the window.
- LLM360 (`amber-train`, `k2-train`, `k2v2_train`, `Analysis360`, `Reasoning360`): no merged PRs in the window; `Eval360` has 2 merged PRs from one author, too little evidence.
- Swiss AI (`evals-post-train`, `Megatron-LM` fork, `pretrain-data`, `pretrain-code`): merged PRs come from the Swiss AI / EPFL / ETH team or a single unclear author.
- Archived: `marin-community/levanter` (now inside marin), `NVIDIA-NeMo/Skills`, `NVIDIA-NeMo/Megatron-Bridge`.
- `NVIDIA-NeMo/Evaluator` and `NVIDIA/Model-Optimizer` were not assessed in detail.

The Claude prompt for contributing to these repos is [`prompts/claude-fully-open-labs.md`](./prompts/claude-fully-open-labs.md).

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
