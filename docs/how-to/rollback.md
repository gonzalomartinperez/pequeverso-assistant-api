# Roll back a change on develop

Release repositories roll back by reverting the merge, never by force-pushing. This procedure was
rehearsed on 2026-12-05 (PVA-M6) with a test-only change; the receipt is at the end.

## Steps

1. Find the merge commit of the pull request: `gh pr view <n> --json mergeCommit -q .mergeCommit.oid`.
2. Fresh worktree from `origin/develop`:
   `git worktree add ~/projects/github/gonzalomartinperez/wt/paa-rollback -b revert/<slug> origin/develop`.
3. Revert the merge against its first parent: `git revert -m 1 <sha>`. Reword the message to a
   Conventional Commit (`revert: ...`) with the attribution trailer; amend with `git commit --amend -F <file>`.
4. Push and open a pull request into `develop` (`gh pr create --base develop --body-file <file>`).
   State what is reverted, why, the evidence and the risk. Never use `--admin`.
5. Merge only with green CI: `gh pr checks <n> --watch && gh pr merge <n> --merge --delete-branch`.
   If the branch is behind, `gh pr update-branch <n>` and wait again.
6. Remove the worktree: `git worktree remove <path>`.

## Re-apply the change

Reverting a revert restores the original change. Repeat steps 1 to 6 with the merge commit of the
revert pull request (`revert: re-apply ...`). Do not cherry-pick the original commits again: git
treats them as already applied.

## Production

This repository deploys nothing (`vps-ops` owns deploys). A rollback of a released version is a
`vps-ops` re-deploy of the previous image digest; see
[the deployment contract](../reference/deployment-contract.md). Rolling back `main` is a release
matter and needs the owner.

## Rehearsal receipt (2026-12-05)

| Step | Pull request | Result |
|---|---|---|
| Revert of the OD-53 grep test (PR 199, merge 56a15dc) | #204 | merged green on `develop` |
| Re-apply (revert of the revert) | the pull request that carries this page (revert of #204, merge 0372f79) | merged green on `develop` |
