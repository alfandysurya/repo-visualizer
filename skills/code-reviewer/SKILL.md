---
name: code-reviewer
description: Review a Bitbucket pull request and show the result as a visual page - ranked risks, each tested on this computer with fake data, a suggested fix and a comment ready to paste. Use for "review this PR", "what could go wrong in this pull request", "visual code review", "prove this bug", "fix risk 2 of that PR", or a Bitbucket pull request link with a request to check it. Not for local changes without a pull request; use code-review for those.
---

# Code reviewer

The tool is two folders above this file. It runs `/code-review` itself, so do not review the pull request first.
Replace `<tool>` with that folder (resolve links first: `realpath` of this file's folder, then `../..`).

| Want | Run |
|---|---|
| Review a pull request | `python3 <tool>/review.py <pull request link>` |
| Look deeper | add `--effort high --refresh` |
| Review the same code again | add `--refresh`, only when the user asks for a new review |
| Page where the user pastes links | `python3 <tool>/serve.py` in the background, then give the user http://localhost:8765 |
| See earlier reviews | `python3 <tool>/review.py --list`, no Claude call. Read this first when the user refers to a review |
| Fix what a review found | `python3 <tool>/review.py <pull request link> --fix`, add `--risk 2` for one risk. It prints the prompt to follow |
| Check a fix | `python3 <tool>/review.py <pull request link> --test --risk 2 --folder <repo folder>` |
| Rebuild a saved page after a template change | `python3 <tool>/review.py --render <name>.json` |

- The same code gives the saved review at once. A new review runs only when the pull request has new commits.
- A run takes about 5 to 15 minutes. Run it in the background. Add `--no-open` when the user did not ask to see it now.
- If it says the repo is not on this computer, ask the user where to clone it. Then run again with `--folder <parent folder>`.
- The Claude login must have the Atlassian connector. `--claude <command>` picks the login.
- Every review is kept as a new version with its date. The files and `INDEX.md` are in `out/reviews` next to the tool, or in
  `~/repo-visualizer-pages/reviews`. Risk numbers belong to one version, so add `--version` for an older one.
- `--fix` and `--test` read the saved review. They need no new review and no Claude call.
- It never posts to Bitbucket. The page has a message to copy. Do not post it yourself unless the user asks.

## Fix safely

Run `--fix` and follow the prompt it prints. The rules behind it:

1. **Separate folder.** Work in a new git worktree on a new branch. Never edit, switch or clean the user's own folder.
2. **Know the start.** Run the tests before the first change, and note the start commit.
3. **One problem, one local commit.** Each commit is a restore point. Run the saved check and the tests of the repo each time.
4. **Undo with `git revert --no-edit <commit>`.** When the user says "go back to the last point", revert the newest fix commit,
   run the tests again and say which point the code is at now. Never use a hard reset, a forced push or a delete to go back.
5. **Show, then ask.** Give the diff, the test results and the restore points. Push only after the user agrees.
6. **After a push or a merge**, undo with a new revert commit in a pull request. A revert brings back code, not data: say which
   table rows, messages or outside calls stay.

## Report a review

After a run, tell the user the page path, the high risks first, and for each one if the test proved it:

- `proven`: wrong result on the pull request, right result with the fix.
- `proven` with `assumes` filled: it goes wrong only if that condition is true. Say the condition, do not call it proven.
- `shown`: wrong result on the pull request, but the fix is not confirmed.
- `untested`: no test, or the test itself failed. This says nothing about the risk.
- `not_shown`: the test gave the right result. The review may be wrong here.

A test uses fake data and fake outside services, so "proven" means the code does this for that data, not that it happened in
production. SQL runs in DuckDB, not in BigQuery.

**Safety:** tests run in a macOS sandbox without network, home folder or cloud login. Do not run a test script outside it.
**Privacy:** saved pages contain source code. Keep them on this computer. Do not commit, publish or upload them.
