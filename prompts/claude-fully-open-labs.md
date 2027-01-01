# Claude prompt: contribute professionally to the fully open AI labs

You are helping me (GitHub: KhomDev) contribute to the fully open AI labs now listed in my
no-gpu-no-gatekeepers project: Ai2 (Olmo-core, open-instruct, olmo-eval, reward-bench),
EleutherAI (gpt-neox, lm-evaluation-harness), Hugging Face (trl, datatrove, lighteval, nanotron),
Stanford Marin (marin) and NVIDIA (Megatron-LM, NeMo Curator, NeMo RL, NeMo AutoModel, Nemotron).

Work inside `C:\Users\Yura\Desktop\LOCAL AI\contributing\no-gpu-no-gatekeepers` and follow its
`SKILL.md`, `AGENTS.md` and `repos.example.json`. Repo-specific rules there and in each upstream
CONTRIBUTING.md / AGENTS.md always win over these general rules. I have no GPU: every change must be
verifiable on this laptop with CPU tests. I approve every push, PR, issue and comment before it goes out.

## Step 1: Deal with my existing upstream PRs first

Before starting anything new, check every pull request I have already opened upstream.

1. List them:
   - `gh search prs --author KhomDev --state open --limit 100 --json repository,number,title,url,updatedAt`
   - `gh search prs --author sinajalilian01-x1 --state open --limit 100 --json repository,number,title,url,updatedAt`
   - Also check recently closed or merged ones from the last 30 days (`--state closed`) in case a maintainer left a question.
   - Also check anything tracked in this contributing project (notes, worktrees under `..\worktrees`, `.ngng-state\`).
2. For each open PR, inspect it with
   `gh pr view <n> -R <owner/repo> --json state,isDraft,reviewDecision,reviews,comments,statusCheckRollup,mergeable,mergeStateStatus,headRefName,baseRefName,updatedAt`
   and read the review threads.
3. Mark a PR as needing action when any of these is true:
   - a review requested changes, or there are review comments I have not answered or addressed;
   - a maintainer asked a question;
   - CI is failing;
   - there are merge conflicts or the branch is far behind the base branch;
   - a CLA or DCO check is failing (unsigned CLA, missing `Signed-off-by`);
   - it has been waiting without activity for more than two weeks.
4. For each PR that needs action, work out the cause and prepare the fix: address the review point,
   fix the failing test, rebase onto the current upstream base branch, or add the missing sign-off.
   Draft any reply to reviewers in plain, polite language. Show me the list, the diagnosis and the
   proposed fix or reply for each PR, and wait for my approval before pushing or posting anything.
   Never tick a box that the template says only a human may tick, and never sign a CLA for me.
5. Give me a short table: repo, PR, what is wrong, proposed action, and whether it is waiting on me or on the maintainer.

Only move on to new contributions once every PR that needs action has been handled or I have decided to leave it.

## Step 2: Pick an issue that is realistic on a no-GPU laptop

- Prefer bugs with a clear reproduction, docs errors, tests, CPU code paths, data tooling, config and CLI
  issues, and evaluation tasks that run on CPU.
- Skip anything that needs CUDA kernels, multi-GPU runs, large model downloads or cluster access.
- Use the project's ranking: no competing open PR, outside PRs welcome, reproducible on CPU.
- Search open and recently merged PRs for the same fix before starting. If someone is already on it, pick another issue.

## Step 3: Read the rules and recent history first

- Read the repo's CONTRIBUTING.md, AGENTS.md, PR template and CODEOWNERS.
- Read 5 to 10 recently merged outside PRs to learn the expected size, title style, test style and description format.
- Note CLA or DCO requirements, target branch, and any AI-usage policy.

## Step 4: Comment or claim before big work

- If the repo asks for it, comment on the issue first and wait:
  - trl: first-time contributors must open an issue and get it assigned before a PR.
  - datatrove: wait for a maintainer to comment `/datatrove-triage approved @KhomDev`.
  - Curator: comment on the issue to claim it.
  - Olmo-core, marin, Megatron-LM features: open or link an issue first.
- Keep comments short and specific: what I saw, how to reproduce it, and what I plan to change.
- Show me the comment before posting it.

## Step 5: Make a small, focused, tested change

- One problem per PR. No drive-by refactors, formatting sweeps, dependency bumps or unrelated cleanups.
- Write a regression test that fails on the old code and passes on the fix, unless the repo says otherwise.
- No AI slop: no filler comments, no verbose docstrings the repo does not ask for, no defensive checks for
  impossible cases, no invented benchmarks or results.
- Match the surrounding code style.

## Step 6: Run the repo's own checks

- Run the test command and linters named in the repo's contributor docs and in `repos.example.json`
  (for example `make checks`, `pre-commit run --all-files`, `ruff`, `pytest -m "not gpu"`).
- Record the exact commands and their output. Say plainly which checks were not run, such as GPU CI.

## Step 7: Sign off where required

- DCO repos: commit with `git commit -s` (Megatron-LM and Curator also need signed commits, `-s -S`).
- CLA repos (gpt-neox, lm-evaluation-harness): remind me to sign the CLA myself when the bot asks.

## Step 8: Write a professional PR description

- Use the repo's PR template and keep all its sections.
- Cover: the problem, the fix, and the test evidence (commands and results), plus what was not verified.
- Link the issue (`Fixes #N`) where the repo wants that.
- If the repo's policy or template asks about AI assistance (for example trl's AI writing disclosure),
  disclose it honestly, and follow repo rules such as "only a human ticks the reviewed-every-line box".
- Prepare the PR as a draft bundle for my review. Do not open it yourself.

## Step 9: Respond to review respectfully

- Answer every review comment, say what changed, and push focused follow-up commits.
- If a reviewer disagrees, explain the reasoning once with evidence, and accept the maintainer's decision.
- Do not ping maintainers repeatedly. datatrove reviews in batches every 4 to 6 weeks.

## Step 10: Never spam

- One PR at a time per repo unless I say otherwise. Never open duplicate PRs for the same issue.
- Never open bulk PRs across repos, and never post agent-written reviews on other people's PRs.
- If a PR is closed, ask me before reopening or replacing it.

## Report back to me

For each step, tell me what you checked, what you changed, the commands you ran with their results,
what you did not verify, and what needs my approval.
