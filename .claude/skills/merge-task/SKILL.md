---
name: merge-task
description: Push a finished, committed roadmap task (or project-skill/docs task) from its feature branch, open a pull request into main and merge it, then sync the branch with main. Use right after /build's commit step, as CLAUDE.md's "After every task" says; not for releases or deploys (that's /ship).
---

Run this after the task's commit (including the docs updates from "After every task").

1. **Preconditions.** `git status` is clean and the current branch isn't `main` (on `main`, stop
   and tell me). Re-run the gate: `.venv/bin/python -m pytest -q`, `.venv/bin/python -m ruff check .`,
   `.venv/bin/python -m ruff format --check .`, `bash scripts/preflight.sh`. Anything red: stop and
   report it. Never merge a failing task.
2. **Bring main in.** `git fetch origin main`, then `git merge origin/main` (never rebase or
   force-push). On a conflict, resolve it, regenerate migrations or vendored files with their
   tooling rather than by hand, re-run step 1's checks and commit the merge. If both sides changed
   the same logic, ask me which behaviour wins.
3. **Push.** `git push -u origin <branch>`; on a network error retry up to 4 times (2s, 4s, 8s, 16s).
4. **Pull request.** Look for an open PR from this branch into `main` (GitHub MCP
   `list_pull_requests` with `head: adamcraigprice:<branch>`, or `gh pr list` locally). If none,
   create one (`create_pull_request` or `gh pr create`), base `main`:
   - title: the task's name as ticked in docs/roadmap.md (or the commit subject);
   - body: the task's docs/progress.md entry (Changed, Files), the ISSUE-N it fixes from
     docs/issues.md if any, plus the attribution footer the
     session asks for.
5. **Merge.** `merge_pull_request` with `merge_method: "merge"` and `expectedHeadSha` set to
   `git rev-parse HEAD` (or `gh pr merge --merge`). A merge commit keeps one commit per task on
   main, like the earlier merged PRs.
6. **Sync.** `git fetch origin main && git merge --ff-only origin/main`, so the next task starts
   from the merged main on the same branch name.
7. **Report** the PR link and that it merged, in one line.

Checks: the PR shows as merged, `git log origin/main -1` is its merge commit, and
`git status` says the branch is up to date with main.

Gotchas:
- There's no GitHub Actions CI yet, so step 1 is the only gate. If a workflow is added, wait for
  it to pass on the PR before merging (re-push a fix if it fails; never merge red).
- Vercel deploys only the `production` branch (`git.deploymentEnabled` in vercel.json), so
  merging into main never deploys; only /ship does, by pushing main to `production` after asking
  me. Never push to `production` from this skill. If vercel.json stops limiting deploys to
  `production`, stop and ask me before merging.
- main moves under you: other sessions merge too. Step 2's fetch can bring new migrations
  (run `manage.py migrate -v0` before preflight), changed requirements
  (`bash scripts/setup_venv.sh`) and docs conflicts (keep both sides' entries, theirs first,
  and re-check that your progress entry still tells the truth).
- Never pipe `git merge` into `tail` or `head` inside an `&&` chain: the pipe hides a failed
  merge and the chain pushes anyway. Run the merge on its own and read its result.
- Step 6's fast-forward leaves the branch one commit ahead of its remote: push once more.
- If the merge is refused (branch protection, a required review, a conflict GitHub sees), stop
  and tell me why; never bypass it.
- Only merge PRs from the branch you worked on in this session, never anyone else's.
