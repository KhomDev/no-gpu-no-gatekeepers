<p align="center"><img src="assets/logo.png" alt="No GPU, No Gatekeepers" width="180" /></p>

# No GPU, No Gatekeepers

**Ship real, CPU-verified PRs, bug repros, PR reviews, and docs to open-weights AI infrastructure — from any ordinary laptop.**

Closed AI labs want intelligence behind paywalls, rate limits, silent policy flips, and identity verification walls. Open weights and local inference are the only real escape hatch — and they don't maintain themselves.

The biggest myth keeping people on the sidelines is that you need an H100, a $4,000 workstation, or an expensive frontier AI subscription to contribute. **You don't.**

A massive share of real bugs in `llama.cpp`, `vllm`, `ollama`, `sglang`, `unsloth`, `open-webui`, `transformers`, `OpenHands`, `atomic-agents`, and `hermes-agent` live in plain CPU code:
- GGUF metadata and dataset URL parsers
- OpenAI-compatible HTTP servers and tool-call JSON parsers
- Modelfile / Windows path expansion and CLI flags
- Missing edge-case unit tests, broken docs, and un-reproduced bug reports

This repository packages a disciplined, **3-lane CPU-only contributor workflow** as an installable agent skill (`SKILL.md`) and a drop-in `AGENTS.md`.

---

## Quickstart

### Option A: Use as an Agent Skill (`SKILL.md`)
Drop `SKILL.md` into your coding agent's skills directory (Cursor, Claude Code, Codex, Hermes, etc.), open a local contributing folder, and say:
- `"start contributing"`
- `"triage"`
- `"review"`
- `"help maintainers"`

### Option B: Drop-in `AGENTS.md`
1. Create an empty folder on your laptop (e.g., `contributing/`).
2. Copy `AGENTS.md` into that folder.
3. Open your coding agent in that folder and type `"start contributing"`.

Shallow clones (`git clone --depth 1`) and targeted CPU test runs keep disk, RAM, and bandwidth light on any laptop.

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
3. [`ollama/ollama`](https://github.com/ollama/ollama)
4. [`sgl-project/sglang`](https://github.com/sgl-project/sglang)
5. [`unslothai/unsloth`](https://github.com/unslothai/unsloth)
6. [`OpenHands/OpenHands`](https://github.com/OpenHands/OpenHands)
7. [`NousResearch/hermes-agent`](https://github.com/NousResearch/hermes-agent)
8. [`Eigenwise/atomic-agents`](https://github.com/Eigenwise/atomic-agents) *(formerly `BrainBlend-AI/atomic-agents`)*
9. [`open-webui/open-webui`](https://github.com/open-webui/open-webui)
10. [`huggingface/transformers`](https://github.com/huggingface/transformers)

---

## Hard Rules (Zero AI Slop)

Open-source maintainers are drowning in giant, untested, auto-generated PRs. This workflow enforces the opposite:

- **Reproduce first, minimal diff second:** Every bug fix starts with a failing test and touches the fewest lines possible.
- **Strictly CPU-verified, honestly reported:** Never fabricate test outputs. Always report the exact commands run and explicitly state what requires GPU CI.
- **Human-in-the-loop always:** The agent **never** pushes, opens a PR, or posts a GitHub comment/review without your explicit confirmation.

---

## License

[MITNC-1.0 (MIT + NO CLAUDE)](./LICENSE)
