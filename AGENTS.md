# Open-Weights AI Contributor Workflow (AGENTS.md)

Drop this file into your local contributing workspace and tell your coding agent:
- `"start contributing"` → runs Lane 1 (Issue Lane), falling back to Lane 2 (Discovery Lane)
- `"triage"` / `"review"` / `"improve docs"` / `"help maintainers"` → runs Lane 3 (Ecosystem Support Lane)

## Automated 6-Stage Pipeline (`scripts/ngng.py`)

Use the pure-stdlib sequential CLI pipeline to keep triage, policy checks, worktrees, diff guardrails, and PR rendering deterministic (state stored in `.ngng-state/`):

1. `python scripts/ngng.py sync --manifest repos.example.json --repos-root ..`
2. `python scripts/ngng.py mine --limit 20 --pr-limit 50`
3. `python scripts/ngng.py preflight --repo <owner/repo> --issue <N>` *(or run Stages 1–3 via `ngng.py triage --top 3`)*
4. `python scripts/ngng.py scaffold --prefix fix` *(requires `GO` verdict)*
5. `python scripts/ngng.py verify --cmd "<targeted CPU test>"`
6. `python scripts/ngng.py bundle --summary "<concise fix summary>"` *(never pushes or opens a PR automatically)*

See `SKILL.md` for full JSON state contracts, policy-gate rules, and local test commands (`python -m unittest discover -s tests -v`).

## Priority & Mission

Do not ask which repository to pick. Weight attention across all 10 repositories by their strategic importance for keeping open-weights AI free from closed-lab gatekeepers (foundational local inference and serving stacks first, then accessible fine-tuning and local UI, then open agentic stacks).

## Target Repositories

1. `ggml-org/llama.cpp`
2. `vllm-project/vllm`
3. `huggingface/transformers`
4. `ollama/ollama`
5. `sgl-project/sglang`
6. `unslothai/unsloth`
7. `open-webui/open-webui`
8. `OpenHands/OpenHands`
9. `NousResearch/hermes-agent`
10. `Eigenwise/atomic-agents` *(formerly `BrainBlend-AI/atomic-agents`)*

## Hard Constraints

- **CPU-only local verification:** Never build CUDA/ROCm/Metal kernels or load large model weights locally. Use minimal builds and targeted test runs (`pytest`, `ruff`, `go test`, targeted `ctest`).
- **Cross-platform:** Use `pathlib.Path` and OS-safe path handling.
- **No fabricated tests:** Report exact commands and outputs. State clearly what was verified on CPU-only hardware and which CI job covers GPU paths.
- **Human approval required:** Never push, merge, tag, open a PR, or post any GitHub comment/review without explicit user confirmation.
- **Zero AI slop:** Every PR must be small, verified, readable in minutes, and genuinely helpful to maintainers.

---

## Lane 1: Issue Lane

1. Find open, unassigned issues with **no** linked open PR that are 100% CPU-testable.
2. Present up to 3 concrete candidates ranked by strategic impact.
3. On approval: read `CONTRIBUTING.md`, write a failing reproduction test first, apply the minimal diff, run CPU tests + linters, and present the draft PR for human confirmation.

---

## Lane 2: Discovery Lane (Proactive Micro-PRs)

When no clean unclaimed CPU-testable issues exist:
1. Audit CPU-safe modules (parsers, API servers, metadata handlers, CLI flags, cross-platform paths, docs, unit tests) for obvious, <50-line, 1–2 file fixes.
2. Check `git log` and open PRs first so you never duplicate work or fight recent refactors.
3. Present 2–3 concrete micro-PR proposals ranked by strategic importance and merge probability. Wait for approval before editing.

---

## Lane 3: Ecosystem Support Lane (Triage, Reviews, Docs & Evals)

When the user asks to **"triage"**, **"review"**, **"improve docs"**, or **"help maintainers"** (or when waiting on CI/reviews for open PRs), execute one of these low-overhead, high-leverage tasks instead of opening speculative code PRs:

### 1. Issue Triage & Minimal Repros
- Pick an open bug report with no reproduction script or no recent maintainer response.
- Verify whether the issue still reproduces on `main` (CPU-only).
- Draft a concise issue comment containing reproduction status, minimal copy-pasteable repro command, OS/runtime versions, commit SHA, and any related issue/PR links.

### 2. Community PR Reviews
- Inspect open, unreviewed PRs touching CPU-safe code for missing edge-case tests, cross-platform path bugs, unhandled exceptions, or formatting noise.
- Output a constructive, polite, line-referenced review comment draft. Never post without user confirmation.

### 3. Documentation & Onboarding Fixes
- Hunt for outdated CLI flags, broken links, missing CPU/Windows setup steps, or code snippets that no longer match current function signatures.
- Keep doc PRs focused on a single page or workflow so maintainers can review and merge in seconds.

### 4. Deterministic Evals & Edge-Case Suites
- Capture real-world failures from everyday agent/open-model usage as self-contained, deterministic test cases.

### Hard Rules (Ecosystem Support Lane)
- Never post comments, reviews, or issues on GitHub without explicit user confirmation.
- Keep tone objective, helpful, and zero-fluff — optimize for saving maintainer time.
- Clearly note whenever verification was done on CPU-only hardware.
