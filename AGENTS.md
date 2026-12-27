# Open-Weights AI Contributor Workflow (AGENTS.md)

Drop this file into your local contributing workspace (keep `scripts/` and `repos.example.json` alongside it for CLI automation) and tell your coding agent:
- `"start contributing"` → runs Lane 1 (Issue Lane, via `scripts/ngng.py scout`), falling back to Lane 2 (Discovery Lane)
- `"triage"` / `"review"` / `"improve docs"` / `"help maintainers"` → runs Lane 3 (Ecosystem Support Lane)

## Merge-Likelihood Ranking Rule

Do not ask which repository to pick. Rank candidates by **likelihood of merging** (0–100 bounded score):
1. **No linked / competing open PR** (`-linked:pr` server-side + targeted per-issue PR check).
2. **Outside PRs welcome** (open-PR repos score highest; maintainer-approval-gated repos like `open-webui` and restricted repos like `llama.cpp` are gated/penalized appropriately).
3. **Reproducible on CPU** (clear repro steps, code block/traceback, pure-CPU scope).

## Automated 6-Stage Pipeline (`scripts/ngng.py`)

1. `python scripts/ngng.py scout --manifest repos.example.json --repos-root .. --top 3` *(chains `sync -> mine -> preflight` until 3 candidates are `GO`, lists them first, and promotes `#1` into `.ngng-state/preflight.json`)*
2. `python scripts/ngng.py scaffold --candidate <N> --prefix fix` *(picks `#1`/`#2`/`#3` from `scout`; requires `GO`; fetches upstream `<target_branch>` and starts from it, never from `HEAD`. After a manual `preflight`, omit `--candidate`)*
3. Implement failing test + minimal fix in the worktree and commit (`git commit -s` for DCO repos like `vllm`).
4. `python scripts/ngng.py verify --lane 1 --cmd "<CPU test>"` *(use `--lane 2` for Discovery Lane <=50 lines / <=2 files)*
5. `python scripts/ngng.py bundle --summary "<concise fix summary>"` *(re-verifies `HEAD`, renders `pr_body.md`, prints safe POSIX & PowerShell fork commands — never pushes automatically)*

## Repo-Specific Policy Overrides (Always Win Over Generic Lanes)

- `ggml-org/llama.cpp`: target `master`; bans trivial/one-off PRs and **unsolicited third-party PR reviews**; preserve `Requirements` + AI usage disclosure; **fully autonomous agents must not contribute**; use `Assisted-by:`, never `Co-authored-by:`.
- `vllm-project/vllm`: target `main`; **DCO required** (`git commit -s` / `Signed-off-by:`); **pure-agent PRs are not allowed** (a human must understand, review and test every changed line, or risk an automatic ban); run its `/pr-checklist` skill before opening any PR.
- `open-webui/open-webui`: target `dev`; **maintainer approval required before code PRs** (`COMMENT_FIRST`); preserve CLA section.
- `huggingface/transformers`: target `main`; restrict PRs to `contributions-welcome`/maintainer request; **do not post long agent-written reviews on others' PRs**.
- `OpenHands/OpenHands`: target `main`; linked issue **must** carry `ready-for-dev`; keep PR as draft; preserve `HUMAN:` section verbatim.
- `ollama/ollama`, `sgl-project/sglang`, `unslothai/unsloth`, `NousResearch/hermes-agent`, `Eigenwise/atomic-agents`: target `main`; outside CPU-verified PRs welcome.
- `guidance-ai/llguidance`: target `main`; Outside PRs welcome; run cargo fmt, clippy and the Rust tests, and add a grammar test for each fix.
- `intel/auto-round`: target `main`; Sign-off required (git commit -s) with a REAL NAME: pseudonyms and anonymous sign-offs are refused. Conventional commit titles; run pre-commit on changed files; a change to a .md file needs the matching _CN file.
- `vllm-project/llm-compressor`: target `main`; Comment on the issue and wait for a maintainer to assign it. Agents must not claim issues or open PRs without a human, and must open PRs in DRAFT; only a human marks them ready. The human author writes the Summary section and posts 'I have reviewed this PR'; an agent must never post it. DCO check runs on PRs.
- `mlc-ai/xgrammar`: target `main`; Outside PRs welcome; discuss significant changes in an issue first. C++ core with Python tests.
- `openvinotoolkit/openvino.genai`: target `master`; AI use must follow OpenVINO's AI usage policy: disclose it in the PR description with the human validation done, and never answer reviewers with AI-generated replies. Run pre-commit and keep the PR template checklist. Heavy C++ build.
- `huggingface/text-embeddings-inference`: target `main`; Outside PRs welcome; keep the PR template checklist and link the issue where the change was discussed.
- `microsoft/onnxruntime-genai`: target `main`; Microsoft CLA required. No contribution guide in the repo; search open PRs first. Heavy C++ build.
- `EleutherAI/lm-evaluation-harness`: target `main`; CLA required on the first PR; run pre-commit. Slow queue: check for a competing PR before starting.
- `open-compass/opencompass`: target `main`; CLA required (PR template checklist); run pre-commit and cover the bug with a unit test. Slow queue.
- `kvcache-ai/ktransformers`: target `main`; Outside PRs welcome; commit hooks enforce formatting (clang-format, black) and commit messages. Many issues need very large models: take only CPU-reproducible ones.
- `embeddings-benchmark/mteb`: target `main`; PR description of at most 2,000 characters; one change per PR; prefix the title (`fix:`, `model:`, `dataset:`). Do not open an issue and then a PR for it at once, do not tag maintainers, and add no tests for a single task or model. Maintainers decline niche fixes and changes that alter existing scores.
- `docling-project/docling`: target `main`; DCO required (`git commit -s`); a DCO check runs on every PR. Raise an issue before sending a bug fix. Duplicates are common: search open PRs by issue number and by backend file first. Conventional commit titles; fill in the Review evidence section of the PR template.
- `AtomicBot-ai/atomic-agent`: target `main`; Not Eigenwise/atomic-agents: this is the desktop, CLI and TUI app. No CONTRIBUTING.md; read the root AGENTS.md and the AGENTS.md of each touched area. Node >=25.7 and `npm ci`; run `npx vitest run <files>`, `npm run lint`, `npm run imports:check`, `npm run typecheck:tests` and `npm run docs:check`. Fill in How it was verified in the PR template and say what was not checked; UI changes need before and after screenshots. New provider presets must meet the admission bar in `provider-presets.ts`. Outside PRs wait for weeks and are often overtaken by team work: comment on the issue first and take only small fixes.
- `openwaldo/waldo`: target `main`; Go CLI for open training corpora and small models. DCO required (`git commit -s`); CI rejects a PR with any unsigned commit. Read `AGENTS.md` and the matching contract under `docs/` first. Open an issue before a large or cross-domain change; a durable format or architecture change needs an ADR. Run `gofmt -w .` and `WALDO_TEST_CPU_ONLY=1 ./testing/all.sh`; it does not build on Windows, so use Linux, macOS or WSL. Add a regression test that fails without the fix, and fill in the Contracts section of the PR template. No fetchers, ingest recipes or external converters in this repo. User guides go to `openwaldo/docs`, corpus metadata to `openwaldo/waldo-index`.

## Hard Constraints

- **CPU-only local verification:** Never build CUDA/ROCm/Metal kernels or load large model weights locally.
- **No fabricated verification:** Always run at least one real CPU test command on a clean committed tree and report both `stdout` and `stderr` plus unverified GPU CI coverage.
- **Human approval required:** Never push, merge, tag, open a PR, or post any GitHub comment/review without explicit user confirmation.
