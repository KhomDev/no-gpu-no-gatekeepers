<p align="center"><img src="assets/logo.png" alt="No GPU, No Gatekeepers" width="180" /></p>

# No GPU, No Gatekeepers

**Ship real, CPU-verified PRs, bug repros, PR reviews, and docs to open-weights AI infrastructure — from any ordinary laptop.**

Closed AI labs want intelligence behind paywalls, rate limits, silent policy flips, and identity verification walls. Open weights and local inference are the only real escape hatch — and they don't maintain themselves.

The biggest myth keeping people on the sidelines is that you need an H100, a $4,000 workstation, or an expensive frontier AI subscription to contribute. **You don't.**

A massive share of real bugs in `llama.cpp`, `vllm`, `transformers`, `ollama`, `sglang`, `unsloth`, `open-webui`, `OpenHands`, `hermes-agent`, and `atomic-agents` live in plain CPU code:
- GGUF metadata and dataset URL parsers
- OpenAI-compatible HTTP servers and tool-call JSON parsers
- Modelfile / Windows path expansion and CLI flags
- Missing edge-case unit tests, broken docs, and un-reproduced bug reports

This repository packages a disciplined **3-lane CPU-only contributor workflow** (`SKILL.md` + drop-in `AGENTS.md`) backed by a **zero-dependency, 6-stage sequential Python CLI pipeline** (`scripts/ngng.py`) and 4 stdlib test suites.

---

## Quickstart

### Option A: Use the 6-Stage Python CLI Pipeline (Pure Stdlib, Zero `pip install`)

```bash
# 1. Copy the ranked 10-repo manifest
cp repos.example.json repos.json

# 2. Run sync -> mine -> preflight for the top 3 CPU-verifiable candidates
python scripts/ngng.py triage --manifest repos.json --repos-root .. --top 3

# 3. Scaffold an isolated git worktree (only when preflight verdict is GO)
python scripts/ngng.py scaffold --prefix fix

# 4. Verify minimal diff, zero secret/local-path leaks, and CPU unit tests
python scripts/ngng.py verify --cmd "python -m pytest tests/test_target.py"

# 5. Render .ngng-state/pr_body.md and print human-review push/PR commands
python scripts/ngng.py bundle --summary "Minimal CPU-verified fix with regression test."
```

Every stage (`01_sync_repos.py` .. `06_render_pr_bundle.py`) is also runnable standalone and hands off versioned JSON state in `.ngng-state/`. See `SKILL.md` for full Windows PowerShell/bash examples, JSON state contracts, and the policy-gate decision tree.

### Option B: Use as an Agent Skill (`SKILL.md`) or Drop-in `AGENTS.md`
- Drop `SKILL.md` into your coding agent's skills directory (Cursor, Codex, Hermes, etc.) or copy `AGENTS.md` into your contributing workspace.
- Trigger with `"start contributing"`, `"triage"`, `"review"`, or `"help maintainers"`.

---

## The 6-Stage Pipeline

| Stage | Command | Output Artifact | What It Does |
| --- | --- | --- | --- |
| 1 | `ngng.py sync` | `.ngng-state/repos.json` | Inspects local clones, optionally fast-forwards clean default branches (`--pull`), detects CPU toolchains |
| 2 | `ngng.py mine` | `.ngng-state/candidates.json` | Filters out GPU-only, assigned, excluded-label, and competing-PR issues via `gh`; scores CPU candidates deterministically |
| 3 | `ngng.py preflight` | `.ngng-state/preflight.json` | Reads `CONTRIBUTING.md`, PR templates (`HUMAN:`/`AGENT:`), CLA/DCO, and open-PR file overlaps; emits `GO` / `COMMENT_FIRST` / `SKIP` |
| 4 | `ngng.py scaffold` | `.ngng-state/session.json` | Creates a sanitized branch and isolated external `git worktree` (refuses non-`GO` unless `--force`) |
| 5 | `ngng.py verify` | `.ngng-state/verification.json` | Enforces minimal-diff guardrails, scans diff for secrets/local paths, runs CPU tests (`shell=False`) |
| 6 | `ngng.py bundle` | `.ngng-state/pr_body.md` | Renders PR body (preserving `HUMAN:` sections), runs final leak scan, prints human-review `git push` & `gh pr create --draft` commands |

---

## The 3-Lane Workflow

| Lane | Trigger | What it does |
| --- | --- | --- |
| **Lane 1: Issue Lane** | Default (`"start contributing"`) | Finds unassigned, CPU-testable open issues with no linked PR. Reproduces with a failing test first, applies the minimal fix, verifies locally on CPU. |
| **Lane 2: Discovery Lane** | When Lane 1 has no clean unclaimed issues | Audits CPU-safe code for obvious, **<50-line, 1–2 file** micro-PRs (silent bugs, path handling, missing edge-case tests, docs drift). Checks `git log` and open PRs first. |
| **Lane 3: Ecosystem Support Lane** | `"triage"`, `"review"`, `"improve docs"`, `"help maintainers"` | High-leverage maintainer relief: minimal CPU repros on stale bug reports, line-referenced community PR reviews, focused doc fixes, and deterministic failure evals. |

---

## Target Repositories (10)

Prioritized by strategic importance for open-weights AI standing against closed-lab gatekeepers:

1. [`ggml-org/llama.cpp`](https://github.com/ggml-org/llama.cpp)
2. [`vllm-project/vllm`](https://github.com/vllm-project/vllm)
3. [`huggingface/transformers`](https://github.com/huggingface/transformers)
4. [`ollama/ollama`](https://github.com/ollama/ollama)
5. [`sgl-project/sglang`](https://github.com/sgl-project/sglang)
6. [`unslothai/unsloth`](https://github.com/unslothai/unsloth)
7. [`open-webui/open-webui`](https://github.com/open-webui/open-webui)
8. [`OpenHands/OpenHands`](https://github.com/OpenHands/OpenHands)
9. [`NousResearch/hermes-agent`](https://github.com/NousResearch/hermes-agent)
10. [`Eigenwise/atomic-agents`](https://github.com/Eigenwise/atomic-agents) *(formerly `BrainBlend-AI/atomic-agents`)*

---

## Running Tests & Linting

All 4 suites (`tests/test_unit.py`, `tests/test_property.py`, `tests/test_integration.py`, `tests/test_adversarial.py`) require only Python 3.10+ standard library:

```bash
python -m unittest discover -s tests -v
ruff check scripts tests
```

---

## Hard Rules (Zero AI Slop)

Open-source maintainers are drowning in giant, untested, auto-generated PRs. This workflow enforces the opposite:

- **Reproduce first, minimal diff second:** Every bug fix starts with a failing test and touches the fewest lines possible.
- **Strictly CPU-verified, honestly reported:** Never fabricate test outputs. Always report the exact commands run and explicitly state what requires GPU CI.
- **Human-in-the-loop always:** Neither the agent nor any script in `scripts/` ever pushes, opens a PR, or posts a GitHub comment/review automatically.

---

## License

[MITNC-1.0 (MIT + NO CLAUDE)](./LICENSE)
