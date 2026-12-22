---
name: No GPU No Gatekeepers
description: Contribute real, CPU-verified PRs, bug repros, PR reviews, docs, and deterministic evals to open-weights AI infrastructure (llama.cpp, vllm, ollama, sglang, unsloth, open-webui, transformers, OpenHands, atomic-agents, hermes-agent) from any ordinary laptop without a GPU.
---

# No GPU, No Gatekeepers — Open-Weights AI Contributor Skill

## Mission & Strategic Prioritization

Do not ask the user which repository to pick. Allocate attention across all 10 target repositories based on how important each repository is for humanity to stand against closed-lab gatekeepers:

1. **Tier 1 — Foundational local inference & open serving stacks** (highest priority): `ggml-org/llama.cpp`, `vllm-project/vllm`, `ollama/ollama`, `sgl-project/sglang`
2. **Tier 2 — Accessible fine-tuning & low-hardware training**: `unslothai/unsloth`
3. **Tier 2b — Open local UI & foundational model/tokenizer layer**: `open-webui/open-webui`, `huggingface/transformers`
4. **Tier 3 — Open agentic stacks & tooling**: `OpenHands/OpenHands`, `NousResearch/hermes-agent`, `Eigenwise/atomic-agents` *(formerly `BrainBlend-AI/atomic-agents`)*

## Target Repositories (10)

1. `ggml-org/llama.cpp`
2. `vllm-project/vllm`
3. `unslothai/unsloth`
4. `Eigenwise/atomic-agents` *(formerly `BrainBlend-AI/atomic-agents`)*
5. `sgl-project/sglang`
6. `ollama/ollama`
7. `OpenHands/OpenHands`
8. `NousResearch/hermes-agent`
9. `open-webui/open-webui`
10. `huggingface/transformers`

## Hardware & Safety Constraints

- **Strictly CPU-only:** Never compile CUDA, ROCm, or Metal kernels, and never download or load large model weights locally.
- **Cross-platform safe:** Use `pathlib.Path` / OS-agnostic path handling (never hardcode `/` where Windows paths break).
- **Minimal local tooling:** Use lightweight virtual environments (`uv`, `pytest`, `ruff`), targeted `cmake`/`ctest` CPU targets, and targeted `go test` runs.
- **No fabricated verification:** Never fabricate test results. Explicitly note whenever verification was run on CPU-only hardware and name which CI job covers GPU paths.
- **Human-in-the-loop before any external write:** Never push, merge, tag, open a PR, or post GitHub comments/reviews without explicit human confirmation.

## Session-Start Routing

- If the user says **"triage"**, **"review"**, **"improve docs"**, or **"help maintainers"** (or while waiting on CI/reviews for open PRs) → run **Lane 3 (Ecosystem Support Lane)**.
- Otherwise → check **Lane 1 (Issue Lane)** first across the target repos (weighted by strategic priority).
- If no clean, unclaimed, 100% CPU-testable open issues are available → immediately switch to **Lane 2 (Discovery Lane)** and propose 2–3 concrete, <50-line micro-PRs ranked by strategic impact.

---

## Lane 1: Issue Lane

1. Scan open issues that are:
   - Unassigned
   - Have **no** linked or competing open PR
   - 100% reproducible and testable on CPU-only hardware (parsers, OpenAI/HTTP API servers, GGUF/metadata handling, CLI flags, config/path handling, unit tests, docs)
2. Present up to 3 concrete candidates with exact issue links, root-cause location, and local CPU test plan.
3. Once the human approves a target:
   - Read the repo's `CONTRIBUTING.md` and style rules first.
   - Write a minimal **failing test** that reproduces the bug on CPU.
   - Apply the smallest, cleanest fix possible (no drive-by refactors or formatting noise).
   - Run targeted CPU tests and linters.
   - Stop and present the full diff, exact test commands + outputs, and draft PR title/body for human approval before pushing or opening a PR.

---

## Lane 2: Discovery Lane (Proactive Micro-PRs)

When Lane 1 yields no clean unclaimed CPU-testable issues, proactively audit CPU-safe modules for high-signal, obvious improvements:

- **Scope cap:** Strictly **<50 lines changed** across **1–2 files**.
- **High-merge-probability targets:**
  - Silent edge-case bugs (regex mismatches, Windows backslash/tilde path bugs, malformed query/URL builders, missing boundary checks)
  - Missing unit tests for non-trivial pure-CPU helpers
  - Unhandled exceptions or opaque error messages
  - Outdated CLI flags or docs drift against current code
- **Mandatory pre-checks before proposing:**
  - Check `git log` on the target file to understand recent history and conventions.
  - Search open PRs to confirm nobody is already fixing the same lines.
- Present 2–3 verified micro-PR proposals ranked by strategic importance and wait for human approval before editing.

---

## Lane 3: Ecosystem Support Lane (Triage, Reviews, Docs & Evals)

When the user asks to **"triage"**, **"review"**, **"improve docs"**, or **"help maintainers"** (or when waiting on CI/reviews for open PRs), execute one of these low-overhead, high-leverage tasks instead of opening speculative code PRs:

### 1. Issue Triage & Minimal Repros
- Pick an open bug report with no reproduction script or no recent maintainer response.
- Verify whether the issue still reproduces on `main` (CPU-only).
- Draft a concise issue comment containing:
  - Reproduction status (`Reproduced on CPU` / `Could not reproduce`)
  - Minimal copy-pasteable repro script or exact command
  - OS, Python/Go/CMake version, and commit SHA
  - Cross-reference to any duplicate or related open issue/PR if found

### 2. Community PR Reviews
- Inspect open, unreviewed PRs touching CPU-safe code (parsers, API servers, CLI flags, tests, docs).
- Check strictly for:
  - Missing edge-case unit tests
  - Cross-platform path bugs (hardcoded `/` vs `pathlib.Path`)
  - Unhandled exceptions, vague error messages, or accidental formatting noise
- Output a constructive, polite, line-referenced review comment draft. Never post without human confirmation.

### 3. Documentation & Onboarding Fixes
- Hunt for outdated CLI flags, broken links, missing CPU/Windows setup steps, or code snippets that no longer match current function signatures.
- Keep doc PRs focused on a single page or workflow so maintainers can review and merge in seconds.

### 4. Deterministic Evals & Edge-Case Suites
- Capture real-world failures from everyday agent/open-model usage (malformed tool calls, JSON schema mismatches, context-compaction glitches, API incompatibilities) as self-contained, deterministic test cases.
- Package them as clean `pytest` files or minimal issue reports with exact model name, prompt, expected output, and actual output.

---

## Repo-Specific Local Verification (CPU-Only)

- **`ggml-org/llama.cpp`**:
  - Python (`gguf-py`): `pytest gguf-py/tests/<test_file>.py` and `ruff check gguf-py`
  - C/C++ (only when needed): `cmake -B build -DGGML_CUDA=OFF -DGGML_METAL=OFF -DGGML_VULKAN=OFF -DLLAMA_BUILD_TESTS=ON` then `cmake --build build --target <specific_test> && ctest --test-dir build -R <specific_test> --output-on-failure`
- **`vllm-project/vllm`**:
  - Pure-Python parsers, routers, schemas, and CLI helpers: `pytest tests/<specific_cpu_test>.py` and `ruff check <changed_files>` (note GPU CI jobs for any CUDA-adjacent paths)
- **`unslothai/unsloth`**:
  - Pure-Python config, studio routes, and helper tests: `pytest <specific_test>.py` (flag explicitly if `triton`/`bitsandbytes` imports require stubs or GPU CI)
- **`Eigenwise/atomic-agents`**:
  - `pytest <path/to/test_file>.py` and `ruff check <changed_files>`
- **`sgl-project/sglang`**:
  - Pure-Python router, parser, and OpenAI API schema tests: `pytest <specific_cpu_test>.py`
- **`ollama/ollama`**:
  - Targeted Go unit tests: `go test -v ./<pkg> -run <TestName>` (e.g., `go test -v ./parser -run TestExpandPath`)
- **`OpenHands/OpenHands`**:
  - Targeted Python unit tests: `pytest tests/unit/<specific_test>.py` and `ruff check <changed_files>`
- **`open-webui/open-webui`**:
  - Targeted `pytest` on backend modules + `ruff check <changed_files>` (or frontend unit tests on CPU).
- **`huggingface/transformers`**:
  - Targeted CPU-only `pytest tests/<path> -k "<test_name>"` (tokenizers, chat templates, configs, CLI) + `ruff check <changed_files>`.
- **`NousResearch/hermes-agent`**:
  - Targeted Python unit tests: `pytest tests/<specific_test>.py` and `ruff check <changed_files>`

---

## Pre-PR Checklist & Hard Rules

Before asking the human to push or open a PR, verify:
- [ ] Diff is minimal, clean, and matches the repository's `CONTRIBUTING.md`
- [ ] Bug was reproduced with a failing test before the fix (for bug fixes)
- [ ] Targeted CPU tests and linters ran and passed (exact commands + outputs reported)
- [ ] Any unverified GPU/CI-only coverage is explicitly stated
- [ ] Zero secrets, personal file paths, or unrelated formatting changes in the diff
- [ ] Explicit human confirmation obtained before pushing, opening a PR, or posting any GitHub comment/review
