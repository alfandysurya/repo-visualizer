<p align="center">
  <img src="docs/icon.svg" alt="Repo Visualizer logo: one box that sends data to two others" width="96" height="96">
</p>
<h1 align="center">Repo Visualizer: see how a codebase works</h1>
<p align="center">A Claude Code skill that turns any git repo into an animated page: what is sent, how it is processed and what comes out.<br>
Bitbucket and GitHub links · local folders · works offline once made</p>

<p align="center">
  <img src="docs/demo.gif" alt="Demo: data moves step by step through the parts of an app, then the input, process and output of a step, and the code behind it" width="820">
</p>
<p align="center"><a href="docs/demo.mp4?raw=true"><b>Download the full demo video</b></a> (50 seconds, 2.5 MB, no sound)</p>

<p align="center">
  <img src="docs/dark.png" alt="Dark mode, with the flows on the left, the chart in the middle and the step details below" width="405">
  <img src="docs/home.png" alt="Web page where you paste a Bitbucket or GitHub link" width="405">
</p>
<p align="center"><sub>The demo shows a saved example page for <a href="https://github.com/alfandysurya/nihongo-dojo">nihongo-dojo</a>, a Japanese study app. The wait for Claude is cut.</sub></p>

## Features

**Follow the data**
- Shows the main flows of a repo, each from what starts it to the final effect.
- Every step has an input, a process and an output, with example values.
- Arrows show which way data moves. Red step numbers mark steps that change or send data.
- Colors tell parts apart: people, endpoints, code, storage and outside services.

**Explore**
- Play, pause, change speed, or walk through one part at a time.
- Open an input, process or output in a large view, with the player still at hand.
- Read the code behind a step in editor-style colors, with a link to the exact line.
- Drag, zoom and full screen. Light and dark mode. Works on phones too.

**Stay honest**
- Quoted code is checked against the repo. A flow that the code does not support is dropped.
- A repo with no start-to-end flow gets a reason, not an invented page.

## Review a pull request

`review.py` turns a Bitbucket pull request into a page of ranked risks.

- **Finds** problems with Claude Code's own `/code-review`.
- **Tests** each one on your computer with fake data, on the code before the pull request, with it, and with the suggested fix.
- **Ranks** them by how bad and how likely they are.
- **Shows** each one as a short story in 4 steps. The proof, the fix and a comment to copy are one click away.
- **Hands over** to Claude: "Copy prompt to fix" gives Claude Code the problem, the suggested fix and a command that tests its work.

```
python3 review.py https://bitbucket.org/team/repo/pull-requests/12
```

The same code again shows the saved review. New commits get a new one, and `--refresh` forces one.
Every review is kept as its own version with a date. `python3 review.py --list` shows them all, and `INDEX.md` in the
`reviews` folder holds the same list.

Or paste the link in the web page of `serve.py`. It needs the Atlassian connector in your Claude login, and an SSH key for
Bitbucket. If the repo is not on your computer, it asks where to clone it. Nothing is posted to Bitbucket.

Tests run in the macOS sandbox: no network, no home folder, no cloud login. On other systems the page has no tests. Tests are
Python only, and SQL for BigQuery runs in DuckDB, so small differences are possible.

## Why it uses Claude

<p align="center">
  <img src="docs/with-and-without-claude.png" alt="This repo explained twice, stopped at the same line of code. Without Claude: 27 steps named after functions. With Claude: 8 steps in plain words." width="820">
</p>

This repo explained twice, stopped at the same line of code:

- **Without Claude:** 27 steps, most of them named after functions, such as "generate calls check". You get a map of the code.
- **With Claude:** 8 steps in plain words, from pasting a link to the finished page, with example values going in and out.

The left side comes from a rough test script that is not part of this tool. The tool needs Claude to explain a repo.
The right side is the saved example in `site/examples`, also written by Claude.

## Install as a Claude skill

In Claude Code:

```
/plugin marketplace add alfandysurya/repo-visualizer
/plugin install repo-visualizer@repo-visualizer
```

Or clone it into your skills folder:

```
git clone https://github.com/alfandysurya/repo-visualizer ~/.claude/skills/repo-visualizer
```

Then ask Claude Code: "explain this repo", with a link or inside the repo folder. `SKILL.md` tells Claude what to do.

## Needs

- Python 3.12 or newer, and git
- [Claude Code](https://claude.com/claude-code), logged in
- Read access to the repo you want to explain (Bitbucket uses your SSH key)

## Use without the skill

```
python3 serve.py
```

Your browser opens. Paste a Bitbucket or GitHub link. A new page takes about 1 to 3 minutes and uses your Claude account.
The same commit with the same focus reuses the saved page.

`--claude <command>` picks the Claude command, and so the login. The default is `claude2` if you have it, otherwise `claude`.

Without the web page:

```
python3 explain.py <folder or link>
python3 explain.py <folder or link> --focus "the checkout flow"
python3 explain.py <folder or link> --refresh   # new page although nothing changed
python3 explain.py --render <name>.json     # rebuild a page, no Claude call
```

## Limits

- It shows a few main flows, not all of them. Use `--focus` for one part of a big repo.
- A repo with no start-to-end flow gets a reason instead of a page. Name one part in the focus to explain it anyway.
- Claude writes the explanation. The tool checks that quoted code exists, not that the explanation is right.
- `serve.py` has no login. Only this computer can open it. Do not put it on a network as it is.
- Pages are saved in `~/repo-visualizer-pages`, or in `out/` next to the tool if you create that folder. They contain code
  from the repo they explain. Share a page only with people who may see that code.

## Test

```
python3 test_explain.py
python3 test_review.py
```

## Website

`site/` holds the landing page and its examples. `python3 site/build.py` builds it into `site/dist`, without a Claude call.
It is not published yet. To publish it: turn on GitHub Pages with "GitHub Actions" as the source, then run the "Publish website" workflow.
The example pages are public, so add only repos whose code you may publish.

## More projects

Other open-source projects by [@alfandysurya](https://github.com/alfandysurya):

- [clam](https://github.com/alfandysurya/clam): run two Claude Code accounts on one computer and move chats between them.
- [nihongo-dojo](https://github.com/alfandysurya/nihongo-dojo): free JLPT N5 and N4 Japanese study app.

## License

Code is under the [MIT License](LICENSE). The Inter and JetBrains Mono fonts use the SIL Open Font License (see `fonts/`).
