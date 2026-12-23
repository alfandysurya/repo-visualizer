#!/usr/bin/env python3
"""Build the landing page and its example pages into site/dist. No Claude call: the examples are saved JSON files.

  python3 site/build.py      then open site/dist/index.html

A new example: explain a public repo with explain.py, then copy its .json from ~/repo-visualizer-pages to site/examples
and add its name to ORDER. The page shows code from that repo to everyone, so use only code you may publish.
"""
import json, re, shutil, sys
from html import escape
from pathlib import Path

SITE = Path(__file__).resolve().parent
ROOT, DIST = SITE.parent, SITE / "dist"
sys.path.insert(0, str(ROOT))
from explain import render  # noqa: E402

ORDER = ["nihongo-dojo", "clam", "repo-visualizer"]  # the first flow of the first one plays at the top of the page
PHASES = [("sent", "Input"), ("process", "Process"), ("result", "Output")]


def example_page(data):
    """The normal page, with its "All repos" link going back to the landing page."""
    page, n = re.subn(r'(<a\b[^>]*\bid="home"[^>]*\bhref=)"/"', r'\1"../index.html"', render({**data, "home": True}))
    if n != 1:
        sys.exit("page.html has no home link to point at the landing page. Update example_page() in site/build.py.")
    return page


def card(name, data):
    flows = "".join(f"<li>{escape(f['name'])} <small>{len(f['steps'])} steps</small></li>" for f in data["flows"])
    repo = data["repo"]["link"].split("/blob/")[0]
    return (f'<article class="card lift"><h3>{escape(name)}</h3><p>{escape(data["summary"])}</p><ul class="flows">{flows}</ul>'
            f'<div class="row"><a class="btn second" href="examples/{name}.html">Watch it<span class="sr">: {escape(name)}</span></a>'
            f'<a class="quiet" href="{escape(repo)}">Code on GitHub<span class="sr">: {escape(name)}</span></a></div></article>')


def step(flow, i, nodes):
    s = flow["steps"][i]
    a, b = nodes[s["from"]], nodes[s["to"]]
    panels = ""
    for key, title in PHASES:
        body = (f"<p>{escape(s[key])}</p>" if key == "process"
                else f"<b>{escape(s[key]['label'])}</b><pre>{escape(s[key]['example'])}</pre>")
        panels += f'<div class="phase" data-phase="{key}"><h4>{title}</h4>{body}</div>'
    return (f'<li class="step{" on" if i == 0 else ""}" data-at="sent"><h3><i>{i + 1}</i>{escape(s["title"])}</h3>'
            f'<div class="hop"><span class="node" style="--k: var(--{a["kind"]})">{escape(a["label"])}</span><span class="wire" aria-hidden="true"><i></i></span>'
            f'<span class="node to" style="--k: var(--{b["kind"]})">{escape(b["label"])}</span></div><div class="phases">{panels}</div></li>')


def build():
    data = {n: json.loads((SITE / "examples" / f"{n}.json").read_text()) for n in ORDER}
    shutil.rmtree(DIST, ignore_errors=True)
    (DIST / "examples").mkdir(parents=True)
    for name, d in data.items():
        (DIST / "examples" / f"{name}.html").write_text(example_page(d))
    first = data[ORDER[0]]
    flow, nodes = first["flows"][0], {n["id"]: n for n in first["nodes"]}
    page = (SITE / "index.html").read_text()
    for mark, text in {"__THEME__": (ROOT / "theme.js").read_text(), "__CARDS__": "".join(card(n, d) for n, d in data.items()),
                       "__STEPS__": "".join(step(flow, i, nodes) for i in range(len(flow["steps"]))),
                       "__FLOW__": escape(flow["name"]), "__REPO__": escape(ORDER[0]), "__COUNT__": str(len(flow["steps"]))}.items():
        page = page.replace(mark, text)
    (DIST / "index.html").write_text(page)
    for f in (SITE / "site.css", SITE / "inter.woff2", SITE / "inter-OFL.txt", ROOT / "docs" / "icon.svg"):
        shutil.copy(f, DIST)
    print(DIST / "index.html")


if __name__ == "__main__":
    build()
