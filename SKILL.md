---
name: repo-visualizer
description: Make an animated page that explains a git repo from start to end - what is sent, how it is processed, what comes out. Use for "explain this repo", "visualize this repo", "show the flow of <repo>", "how does this repo work end to end", "make a repo visualizer", or a Bitbucket or GitHub link with a request to explain it as a flow chart or animation. Not for a question about one function or file; answer that directly.
---

# Repo visualizer

The tool is in this skill's folder. It starts its own Claude to read the repo, so do not read the repo yourself first.
Replace `<skill>` with the folder of this file.

| Want | Run |
|---|---|
| Explain a repo | `python3 <skill>/explain.py <local folder or link>` |
| One part of a big repo | add `--focus "the checkout flow"` |
| New page although nothing changed | add `--refresh`, only when the user asks for it |
| Page where the user pastes links | `python3 <skill>/serve.py` in the background, then give the user http://localhost:8765 |
| Rebuild a saved page after a template change | `python3 <skill>/explain.py --render <name>.json` (next to the page) |

- A run takes 1 to 3 minutes. Run it in the background or with a 10 minute timeout. It prints the page path and opens it.
  Add `--no-open` when the user did not ask to see it now.
- Always run the command, also for a repo you explained before. The same commit and focus show the saved page again in
  seconds. A new commit gives a new page.
- Add `--focus` only when the user names a part. Keep it to a few plain words, and use the same words for the same part:
  `ls` the folder of an earlier page to see them. Other words give a new page.
- It explains the last commit, not uncommitted changes. Pull request links do not work; use the branch link.
- `--claude claude2` or `--claude claude` picks the login. Without it, the tool uses `claude2` when that command exists.
- "No start-to-end flow found" is an answer, not a crash. Tell the user the reason and offer `--focus` on one part.
- "Still wrong" lines name steps whose quoted code was not found. Tell the user which ones.

After a run, tell the user the page path, the flow names and any warning. The explanation is written by Claude: only the
quoted lines are checked against the code.

**Privacy:** saved pages contain source code. Keep them on this computer. Do not commit, publish or upload them.
