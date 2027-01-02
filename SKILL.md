---
name: no-gpu-no-gatekeepers
description: Contribute real, CPU-verified PRs, bug repros, PR reviews, docs, and deterministic evals to open-weights AI infrastructure (llama.cpp, vllm, transformers, ollama, sglang, unsloth, open-webui, OpenHands, hermes-agent, atomic-agents, llguidance, auto-round, llm-compressor, xgrammar, openvino.genai, text-embeddings-inference, onnxruntime-genai, lm-evaluation-harness, opencompass, ktransformers, mteb, docling, atomic-agent, waldo, Olmo-core, open-instruct, olmo-eval, reward-bench, gpt-neox, trl, datatrove, lighteval, nanotron, marin, Megatron-LM, Curator, RL, Automodel, Nemotron, odysseus) from any ordinary laptop without a GPU.
---

# No GPU, No Gatekeepers — Open-Weights AI Contributor Skill

> **Package layout:** The full skill package consists of `SKILL.md` + `scripts/` + `repos.example.json`. You can follow the 3-lane workflow manually from `SKILL.md` alone, or keep `scripts/` and `repos.example.json` alongside it for the deterministic 6-stage CLI pipeline.

## Mission & Merge-Likelihood Ranking

Do not ask the user which repository to pick. Rank issues and repositories by **likelihood of merging** using a bounded **0–100 additive score** (so high-mergeability CPU bugs in any of the 40 repos can win on merit instead of being crushed by a multiplicative priority weight):

1. **No linked / competing open PR (hard filter + 25 pts):** Stage 2 filters out linked PRs server-side via `-linked:pr` across all open PRs; Stage 3 runs a targeted per-issue `gh pr list --search <issue>` check that also catches open PRs which only mention the issue. Any issue with a competing open PR is excluded (score 0 / verdict `SKIP`).
2. **Outside PRs welcome (0–30 pts):** Repos with an open outside-PR policy score `30`; restricted repos (e.g., `llama.cpp`) score `18`; maintainer-approval-gated repos (e.g., `open-webui`, `transformers`) score `8` (boosted to `24` if explicitly labeled `contributions-welcome`, `help wanted`, `good first issue`, or `ready-for-dev`).
3. **Reproducible on CPU & issue clarity (0–35 pts):** Pure-CPU scope (parsers, CLI, HTTP/OpenAI API, tokenizers, configs, Windows paths, tests), concrete reproduction steps / code blocks / tracebacks, and actionable labels.
4. **Bounded strategic tie-breaker (1–10 pts):** Small tie-breaker by manifest priority (#1 gets 10, #10 and everything after it gets 1), so any of the 40 target repositories can outrank lower-mergeability issues in #1.

## Target Repositories & Real Policy Overrides (40)

**Hard Rule:** Repository-specific `CONTRIBUTING.md`, `AGENTS.md`, and `.github/PULL_REQUEST_TEMPLATE.md` rules **ALWAYS override** generic lanes.

| # | Repository | Default / Target Branch | Outside-PR Policy | Special Gates (Verified Against Repo Docs) |
| --- | --- | --- | --- | --- |
| 1 | `ggml-org/llama.cpp` | `master` | `restricted` | Bans trivial/one-off PRs (max 1 open PR for new contributors); **bans unsolicited third-party PR reviews (bannable)**; preserve `Requirements` + AI usage disclosure in PR template; **fully autonomous agents must not contribute**; credit AI help with `Assisted-by:`, never `Co-authored-by:` |
| 2 | `vllm-project/vllm` | `main` | `open` | **DCO required** (`git commit -s` / `Signed-off-by:`) per `docs/contributing/README.md`; **pure-agent PRs are not allowed** (a human must understand, review and test every changed line; breaches can mean an automatic ban); agents **must run vLLM's `/pr-checklist` skill** before opening a PR, drafts included; no one-off typo/style PRs |
| 3 | `huggingface/transformers` | `main` | `maintainer_approval` | Restricts PRs to `contributions-welcome` / maintainer-requested issues; **asks NOT to post long agent-written reviews on others' PRs** |
| 4 | `ollama/ollama` | `main` | `open` | Open an issue first for non-trivial changes; targeted CPU bug fixes welcome |
| 5 | `sgl-project/sglang` | `main` | `open` | Outside PRs welcome; follow CODEOWNERS / Merge Oncalls |
| 6 | `unslothai/unsloth` | `main` | `open` | Outside PRs welcome for CPU-safe helpers, configs, and docs |
| 7 | `open-webui/open-webui` | `dev` | `maintainer_approval` | **DO NOT open a code PR unless a maintainer explicitly requested it** (or i18n-only); PRs targeting `main` are closed; preserve CLA section |
| 8 | `OpenHands/OpenHands` | `main` | `open` | Keep PR as draft until ready; preserve `HUMAN:` section untouched; the linked issue **must** carry `ready-for-dev` (otherwise `COMMENT_FIRST`) |
| 9 | `NousResearch/hermes-agent` | `main` | `open` | Outside PRs welcome; search open & merged PRs first |
| 10 | `Eigenwise/atomic-agents` | `main` | `open` | Outside PRs welcome; follow PEP 8 and add targeted pytest coverage |
| 11 | `guidance-ai/llguidance` | `main` | `open` | Outside PRs welcome; run cargo fmt, clippy and the Rust tests, and add a grammar test for each fix. |
| 12 | `intel/auto-round` | `main` | `open` | Sign-off required (git commit -s) with a REAL NAME: pseudonyms and anonymous sign-offs are refused. Conventional commit titles; run pre-commit on changed files; a change to a .md file needs the matching _CN file. |
| 13 | `vllm-project/llm-compressor` | `main` | `maintainer_approval` | Comment on the issue and wait for a maintainer to assign it. Agents must not claim issues or open PRs without a human, and must open PRs in DRAFT; only a human marks them ready. The human author writes the Summary section and posts 'I have reviewed this PR'; an agent must never post it. DCO check runs on PRs. |
| 14 | `mlc-ai/xgrammar` | `main` | `open` | Outside PRs welcome; discuss significant changes in an issue first. C++ core with Python tests. |
| 15 | `openvinotoolkit/openvino.genai` | `master` | `open` | Target branch is master. AI use must follow OpenVINO's AI usage policy: disclose it in the PR description with the human validation done, and never answer reviewers with AI-generated replies. Run pre-commit and keep the PR template checklist. Heavy C++ build. |
| 16 | `huggingface/text-embeddings-inference` | `main` | `open` | Outside PRs welcome; keep the PR template checklist and link the issue where the change was discussed. |
| 17 | `microsoft/onnxruntime-genai` | `main` | `open` | Microsoft CLA required. No contribution guide in the repo; search open PRs first. Heavy C++ build. |
| 18 | `EleutherAI/lm-evaluation-harness` | `main` | `open` | CLA required on the first PR; run pre-commit. Slow queue: check for a competing PR before starting. |
| 19 | `open-compass/opencompass` | `main` | `open` | CLA required (PR template checklist); run pre-commit and cover the bug with a unit test. Slow queue. |
| 20 | `kvcache-ai/ktransformers` | `main` | `open` | Outside PRs welcome; commit hooks enforce formatting (clang-format, black) and commit messages. Many issues need very large models: take only CPU-reproducible ones. |
| 21 | `embeddings-benchmark/mteb` | `main` | `open` | PR description of at most 2,000 characters; one change per PR; prefix the title (`fix:`, `model:`, `dataset:`). Do not open an issue and then a PR for it at once, do not tag maintainers, and add no tests for a single task or model. Maintainers decline niche fixes and changes that alter existing scores. |
| 22 | `docling-project/docling` | `main` | `open` | DCO required (`git commit -s`); a DCO check runs on every PR. Raise an issue before sending a bug fix. Duplicates are common: search open PRs by issue number and by backend file first. Conventional commit titles; fill in the Review evidence section of the PR template. |
| 23 | `AtomicBot-ai/atomic-agent` | `main` | `restricted` | Not Eigenwise/atomic-agents: this is the desktop, CLI and TUI app. No CONTRIBUTING.md; read the root AGENTS.md and the AGENTS.md of each touched area. Node >=25.7 and `npm ci`; run `npx vitest run <files>`, `npm run lint`, `npm run imports:check`, `npm run typecheck:tests` and `npm run docs:check`. Fill in How it was verified in the PR template and say what was not checked; UI changes need before and after screenshots. New provider presets must meet the admission bar in `provider-presets.ts`. Outside PRs wait for weeks and are often overtaken by team work: comment on the issue first and take only small fixes. |
| 24 | `openwaldo/waldo` | `main` | `open` | Go CLI for open training corpora and small models. DCO required (`git commit -s`); CI rejects a PR with any unsigned commit. Read `AGENTS.md` and the matching contract under `docs/` first. Open an issue before a large or cross-domain change; a durable format or architecture change needs an ADR. Run `gofmt -w .` and `WALDO_TEST_CPU_ONLY=1 ./testing/all.sh`; it does not build on Windows, so use Linux, macOS or WSL. Add a regression test that fails without the fix, and fill in the Contracts section of the PR template. No fetchers, ingest recipes or external converters in this repo. User guides go to `openwaldo/docs`, corpus metadata to `openwaldo/waldo-index`. |
| 25 | `allenai/Olmo-core` | `main` | `open` | Open or find an issue first; tests in `src/test` named `*_test.py`; update `CHANGELOG.md`. Run `pytest -v src/test -m "not gpu"` and `make checks`. CPU-only PyTorch is fine. |
| 26 | `allenai/open-instruct` | `main` | `open` | External contributors section: CI is CPU on GitHub runners; GPU validation is manual by maintainers. Run `CUDA_VISIBLE_DEVICES="" uv run pytest`, `make style`, `make quality`. Uses Git LFS. |
| 27 | `allenai/olmo-eval` | `main` | `open` | Check open PRs for overlap first; one behavior change per PR with a regression test that fails on the old code; never change an existing spec's measurement in place. Sentence-case imperative title. Fill in the template (affected results, validation, remaining work). Run ruff, `uv run ty check src/` and `uv run pytest tests/ --ignore=tests/integration -v`. |
| 28 | `allenai/reward-bench` | `main` | `open` | No CONTRIBUTING.md; read `CLAUDE.md`. `uv sync --extra dev`; keep the transformers/vllm pins; run `uv run pytest`. Good areas: scoring, dataset loading, docs, tests. |
| 29 | `EleutherAI/gpt-neox` | `main` | `open` | **CLA required** (CLA bot). New features need a proposal issue with motivation, design and planned experiments first. Run `pre-commit run --all-files` and `pytest --forked tests/unit/`. |
| 30 | `huggingface/trl` | `main` | `maintainer_approval` | **First-time contributors must open an issue and get it assigned before a PR**, fill in the template incl. the AI writing disclosure. Fully AI-generated PRs from first-time contributors are not reviewed. Tests use real tiny models, not mocks. |
| 31 | `huggingface/datatrove` | `main` | `maintainer_approval` | **Open an issue and wait for `/datatrove-triage approved @you`** before a PR; issues are posted by a person. Reviews in batches every 4-6 weeks. Declines theoretical edge cases and filter-output changes without evidence. Run `make quality` and `make test`. |
| 32 | `huggingface/lighteval` | `main` | `open` | No CONTRIBUTING.md; search open and merged PRs first. Run `make quality` and pytest on touched tests. Good areas: tasks, metrics, docs, CPU backends. |
| 33 | `huggingface/nanotron` | `main` | `open` | Link the issue, draft while WIP, high-coverage tests required. Mostly GPU training: take config, data, checkpoint and docs fixes testable on CPU. |
| 34 | `marin-community/marin` | `main` | `open` | No typo fixes, stylistic rewrites or speculative refactors; no one-shot agent PRs; open an issue if unsure. Run `./infra/pre-commit.py --all-files --fix` and `uv run --no-project infra/ci/run_tests.py`. PR body: prior vs post-PR behavior, no Summary/Changes/Testing headings, end with `Fixes #NNNN`. |
| 35 | `NVIDIA/Megatron-LM` | `main` | `open` | **DCO + signed commits (`git commit -s -S`)**. PRs start as drafts from a fork; community features must link a feature-request issue. Author must personally review every line. CI needs a maintainer's `/ci <sha>`. Run `tools/autoformat.sh`. |
| 36 | `NVIDIA-NeMo/Curator` | `main` | `open` | **Signed and signed-off commits (`git commit -sS`)**. Comment to claim an issue first. At least 80% test coverage of changes. Run `pre-commit run --all-files` and `pytest -m 'not gpu'`. |
| 37 | `NVIDIA-NeMo/RL` | `main` | `open` | **DCO required (`git commit -s`)**; fork for external contributors; pre-commit (ruff/pyrefly). Only a human ticks the reviewed-every-line box. CI needs `/ok to test <sha>` from a maintainer. |
| 38 | `NVIDIA-NeMo/Automodel` | `main` | `open` | **DCO required**; agents follow `AGENTS.md` and `.agents/contributor-skills/`. Run `ruff format .` and `ruff check --fix .`. Fill in Changelog and Code provenance. CPU unit tests run on `L0_Unit_Tests_CPU`. |
| 39 | `NVIDIA-NeMo/Nemotron` | `main` | `open` | **DCO required (`git commit -s`)**; tests for new features. Run `uv run pytest tests/`. Take docs, tests and CPU-side data or config fixes. |
| 40 | `odysseus-dev/odysseus` | `dev` | `open` | Self-hosted AI workspace (Python app, JavaScript frontend, AGPL-3.0). Target `dev`; `main` is the release branch. **Coding agents must open an issue describing the problem before the PR**; bulk agent PRs may be closed. Every PR links its issue (`Fixes #N`) and fills in the PR template, which a CI check enforces. Conventional commits. Run the app and verify the change end to end, or state the gap in How to Test. Read `tests/TESTING_STANDARD.md` and add a behavioral test that fails without the fix. Anything that renders needs screenshots from the running app, existing CSS tokens and no Unicode emoji. Take paths from `src/constants.py`. New features need an issue with `product: approved`; report vulnerabilities privately. Small outside bug fixes often merge within a day and duplicates are common: search open PRs again right before sending. |

## Hardware & Safety Constraints

- **Strictly CPU-only:** Never compile CUDA, ROCm, or Metal kernels, and never download or load large model weights locally.
- **Cross-platform safe:** Explicit `encoding="utf-8"`, `pathlib.Path`, `subprocess.Popen(..., shell=False)` with real process-tree timeout killing (`taskkill /T /F` on Windows, `os.killpg(..., SIGKILL)` on POSIX).
- **Zero third-party dependencies:** All scripts in `scripts/` and all tests in `tests/` use Python 3.10+ standard library only (wrapping only `git` and `gh`).
- **No fabricated verification:** Stage 5 requires at least one `--cmd`, a clean committed worktree (`HEAD != base_sha`), and Stage 6 re-verifies `HEAD` and clean tree before rendering `pr_body.md`. Preflight `COMMENT_FIRST` drafts never claim a reproduction was already run.
- **Strict human-in-the-loop:** No script ever runs `git push`, `gh pr create`, `gh issue comment`, or any remote GitHub write.

---

## 6-Stage Sequential Python CLI Pipeline

Every stage reads the previous stage's versioned JSON artifact from `.ngng-state/` (override with `--state-dir`) and writes atomically. Run via `scripts/ngng.py` or execute any numbered script standalone.

| Stage | Subcommand | Script | Input State | Output State | Purpose |
| --- | --- | --- | --- | --- | --- |
| 1 | `sync` | `scripts/01_sync_repos.py` | `repos.example.json` | `.ngng-state/repos.json` | Inspect local clones, detect upstream vs. fork remotes, optionally fast-forward clean default branches (`--pull`), detect CPU toolchains |
| 2 | `mine` | `scripts/02_mine_cpu_issues.py` | `repos.json` | `.ngng-state/candidates.json` | Query open unassigned issues with server-side `-linked:pr`, strip template boilerplate, filter GPU-only issues (a `[CPU]` title tag or "cpu-only" always wins over GPU words in the body) & excluded labels, rank 0–100 by merge likelihood, cap `--max-per-repo 1` by default |
| 3 | `preflight` | `scripts/03_preflight_policy.py` | `repos.json` + `candidates.json` | `.ngng-state/preflight.json` | Check issue state/assignees/required labels (`contributions-welcome`, `ready-for-dev`), contributing docs, `AGENTS.md`, PR templates, per-issue PR search + `--target-file` overlap against the newest `--pr-scan-limit` open PRs (default 100; says so when there are more); emit `GO` / `COMMENT_FIRST` / `SKIP` / `UNVERIFIED` |
| 4 | `scaffold` | `scripts/04_scaffold_worktree.py` | `preflight.json` (or `--candidate N`) + `repos.json` | `.ngng-state/session.json` | Enforce `GO` verdict, snapshot policy into `session.json`, `git fetch` the upstream `<target_branch>`, then create sanitized branch + isolated external `git worktree` from it (never from `HEAD` or your fork; stops if the fetch fails unless `--no-fetch`) |
| 5 | `verify` | `scripts/05_verify_patch.py` | `session.json` + optional `preflight.json` | `.ngng-state/verification.json` | Require clean tree + committed diff (`HEAD != base_sha`) + >=1 `--cmd`, enforce `--lane 1`/`2` guardrails, DCO sign-off, leak scan, capture `stdout` & `stderr` |
| 6 | `bundle` | `scripts/06_render_pr_bundle.py` | `session.json` + `verification.json` + optional `preflight.json` (used only if it matches the session) | `.ngng-state/pr_body.md` | Re-verify `HEAD`, clean tree & diff, render `pr_body.md` (preserving `HUMAN:` & mandatory sections), print safe POSIX & PowerShell fork push/PR commands |
| 1–3 | `scout` | `scripts/ngng.py scout` | Manifest | `preflight_<repo>_<n>.json`, `scout_summary.json`, `preflight.json` | Lane 1 shortcut: chains `sync -> mine -> preflight`, walking down the ranking until `--top N` candidates are `GO` (at most 4N checks); lists `GO` candidates first, so `#1` is the one promoted to `preflight.json` |

### End-to-End Walkthrough (Windows PowerShell)

```powershell
Copy-Item repos.example.json repos.json

# Lane 1 shortcut: sync -> mine -> preflight until 3 candidates are GO, then scaffold your pick
python scripts/ngng.py scout --manifest repos.json --repos-root .. --top 3
python scripts/ngng.py scaffold --candidate 1 --prefix fix  # or --candidate 2 / --candidate 3

# Or step through Stages 1 -> 6 explicitly:
python scripts/ngng.py sync --manifest repos.json --repos-root .. --pull
python scripts/ngng.py mine --limit 20
python scripts/ngng.py preflight --repo vllm-project/vllm --issue 12345 --target-file vllm/entrypoints/openai/tool_parsers/parser.py
python scripts/ngng.py scaffold --prefix fix  # no --candidate: uses the preflight above (--candidate reads scout results)

# Implement failing test + minimal fix in the worktree, then commit (use git commit -s for DCO repos like vllm)
python scripts/ngng.py verify --lane 1 --cmd "python -m pytest tests/test_parser.py" --cmd "ruff check ."
python scripts/ngng.py bundle --summary "Minimal CPU-verified fix with regression test."
```

### End-to-End Walkthrough (bash / macOS / Linux)

```bash
cp repos.example.json repos.json
python3 scripts/ngng.py scout --manifest repos.json --repos-root .. --top 3
python3 scripts/ngng.py scaffold --candidate 1 --prefix fix  # or --candidate 2 / --candidate 3
# Implement + commit inside the isolated worktree, then verify and bundle:
python3 scripts/ngng.py verify --lane 1 --cmd "python3 -m pytest tests/test_target.py" --cmd "ruff check ."
python3 scripts/ngng.py bundle --summary "Minimal CPU-verified fix with regression test."
```

---

## JSON State Contracts (`.ngng-state/`)

Every JSON artifact uses atomic write (`mkstemp` + `fsync` + `os.replace`) with `schema_version: "1.0"`, `schema_type`, and `generated_at`:

- `repos.json` (`schema_type="repos"`): `toolchains`, `repos[]` including `outside_prs_policy`, `dco_required`, `cla_required`, `review_policy`, `upstream_remote`, `fork_remote`, `fork_owner`.
- `candidates.json` (`schema_type="candidates"`): `candidates[]` with 0–100 `score` and `score_breakdown`, plus `filtered_out[]` and `errors[]`.
- `preflight.json` (`schema_type="preflight"`): `verdict` (`GO` | `COMMENT_FIRST` | `SKIP` | `UNVERIFIED`), `gh_checked`, `policy` (`dco_required`, `cla_required`, `target_branch`, `has_human_agent_markers`, `has_mandatory_template_sections`, `no_unsolicited_reviews`), `maintainer_comment_draft`.
- `scout_summary.json` (`schema_type="scout_summary"`) & `preflight_<repo>_<issue>.json`: full audit trail of all scouted candidates without clobbering the top `GO` selection. `scout` deletes the previous `preflight.json` and `scout_summary.json` first, so a failed run leaves nothing old to scaffold.
- `session.json` (`schema_type="session"`): `worktree_path`, `branch`, `target_branch`, `base_sha`, `upstream_remote`, `fork_remote`, `fork_owner`.
- `verification.json` (`schema_type="verification"`): `passed`, `lane`, `guardrails`, `head_sha`, `dco_required`, `dco_missing_commits`, `diff_stats`, `leak_findings`, `commands[]` (both `stdout` & `stderr`), `gpu_ci_not_run_locally`.
- `pr_body.md`: final leak-checked PR body ready for `gh pr create --body-file`.

---

## Policy-Gate Decision Tree, Guardrails & Safe Quoting

### 1. Stage 3 Verdict Decision Tree

```text
Stage 3 (preflight_policy), first match wins
  ├─ Issue closed OR already assigned?                              ──►  SKIP
  ├─ Open PR references #issue OR overlaps --target-file?           ──►  SKIP
  ├─ Required issue label missing (contributions-welcome,           ──►  COMMENT_FIRST
  │    ready-for-dev) OR maintainer approval required before PR?
  │    (Honest draft without fake repro claim; NEVER auto-posts)
  ├─ --skip-gh passed OR any gh lookup (issue or PRs) failed?       ──►  UNVERIFIED
  │    (NEVER emits GO; Stage 4 refuses unless --force)
  └─ Otherwise                                                      ──►  GO
```

### 2. Stage 5 Lane Guardrails, DCO & Verbatim Logs

- **Lane 1 (Issue Lane, `--lane 1` default):** max **5 files**, **250 lines** (added + deleted).
- **Lane 2 (Discovery Lane, `--lane 2`):** max **2 files**, **50 lines** (added + deleted).
- **Mandatory commit & command:** Fails if 0 `--cmd` arguments are supplied, if the working tree is dirty, or if `HEAD == base_sha`.
- **DCO sign-off:** Automatically verifies every commit in `base_sha..HEAD` has `Signed-off-by:` when `dco_required` is true (e.g., `vllm`).
- **Stdout + stderr preservation:** Both streams are captured and rendered in `pr_body.md` (up to 6,000 chars with head+tail preservation so `unittest`'s `stderr` summary is never dropped).

### 3. Anti-Tamper Re-Verification, Fork Remotes & Safe Shell Quoting (Stage 6)

- Re-verifies `HEAD == verification.head_sha`, clean working tree, and diff leak scan at bundle time.
- Detects upstream (including `upstream_aliases` such as `BrainBlend-AI/atomic-agents`) vs. verified user fork remotes via `git remote -v` + `gh api user`. Refuses to print a push command for any remote that points at upstream, even via `--fork-remote`; requires a fork remote and prints `--base <target_branch> --head <fork_owner>:<branch>` (or warns with `cd <repo> && gh repo fork --remote --remote-name fork`).
- Sanitizes PR titles (`sanitize_title`, replacing `"` and curly quotes with `'`) and emits BOTH POSIX (`quote_posix`) and Windows PowerShell 5.1 native-safe (`quote_powershell_native`) commands.
- Preserves `HUMAN:` sections verbatim (OpenHands) and mandatory `do NOT delete` / `AI usage disclosure` / CLA sections verbatim (llama.cpp, open-webui).

---

## Running All 5 Test Suites & Linter Locally (Zero `pip install`)

- `tests/test_unit.py` — unit tests for `_common`, manifest policies, merge-likelihood ranking, server-side `-linked:pr`, real repo policy fixtures, template preservation, CLI parsing.
- `tests/test_property.py` — seeded (`20261222`) property-based tests (**120–150 randomized trials per property**): slug/branch invariants, PowerShell/POSIX quoting invariants, path containment, bounded 0–100 scoring monotonicity, secret scanner recall/precision, Unicode JSON round-trips.
- `tests/test_integration.py` — real end-to-end `git init --bare` + `git clone` + `git worktree` flows (`scout --top 3`, fork remote + `--head <fork_owner>:<branch>`, `unittest` `stderr` capture, `UNVERIFIED`/`COMMENT_FIRST`/`SKIP` blocks, `vllm` DCO sign-off, missing-fork refusal).
- `tests/test_adversarial.py` — command injection, live Windows PowerShell AST parser verification, process-tree timeout killing (30s grandchild terminated early), post-verify tamper blocking, 0-`--cmd` & Lane 2 guardrails, path traversal, secret/local-path leaks, corrupted state files, prompt-injection templates, and zero personal-username leak checks.
- `tests/test_review_regressions.py` — red-first regression suite covering PowerShell 5.1 `"` native-command argv safety, upstream alias fork protection, valid `gh repo fork --remote --remote-name fork` syntax, `--target-file` overlap, cross-repo DCO state isolation, stale `GO` clearing on empty `scout`, worktree base-ref safety, `transformers`/`OpenHands` label gates, `--candidate <N>`, added-lines-only leak scanning (`hf_`, MSYS, escaped Windows), GPU/template filtering, clean CLI error handling, sabotage gate coverage, `--max-per-repo 1`, `[CPU]` issue retention, upstream fetch before scaffolding, failed-lookup `UNVERIFIED`, scout filling its `GO` list, and upstream AI-contribution notices.

```bash
python -m py_compile scripts/*.py tests/*.py
python -m unittest discover -s tests -v
ruff check scripts tests
```

---

## Session-Start Routing (3-Lane Workflow)

- **Lane 1 (Issue Lane — default / `"start contributing"`):** Run `python scripts/ngng.py scout --top 3`, present the `GO` candidates (`#1`, `#2`, `#3`; one per repo) with their notices, wait for human approval, then run `scaffold --candidate <N> -> fix + commit -> verify --lane 1 -> bundle`.
- **Lane 2 (Discovery Lane — fallback when Lane 1 has no clean issues):** Only in repos whose `CONTRIBUTING.md` allows unsolicited micro-PRs (skip `llama.cpp` trivial fixes, `open-webui`, and `transformers` unsolicited PRs). Strictly **<=50 lines, <=2 files** enforced by `verify --lane 2`.
- **Lane 3 (Ecosystem Support Lane — `"triage"`, `"review"`, `"improve docs"`, `"help maintainers"`):** Minimal CPU bug repros, concise human-owned PR reviews (**NEVER post unsolicited third-party reviews on `llama.cpp` or long agent-written reviews on `transformers`**), focused docs, and deterministic evals. Never post without human confirmation.
