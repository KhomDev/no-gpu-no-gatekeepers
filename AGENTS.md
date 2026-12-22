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

## Hard Constraints

- **CPU-only local verification:** Never build CUDA/ROCm/Metal kernels or load large model weights locally.
- **No fabricated verification:** Always run at least one real CPU test command on a clean committed tree and report both `stdout` and `stderr` plus unverified GPU CI coverage.
- **Human approval required:** Never push, merge, tag, open a PR, or post any GitHub comment/review without explicit user confirmation.
