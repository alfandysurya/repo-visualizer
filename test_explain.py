"""Run: python3 test_explain.py"""
import argparse, copy, subprocess, tempfile
from pathlib import Path
import explain
from explain import check, link_template, only_documents, page_name, parse_link, render, usable

step = {"from": "a", "to": "b", "title": "t", "sent": {}, "process": "", "result": {}, "file": "m.py", "quote": "return  a + b", "near": 2}
good = {"nodes": [{"id": "a", "file": ""}, {"id": "b", "file": "m.py"}], "flows": [{"steps": [step]}]}

with tempfile.TemporaryDirectory() as t:
    src = Path(t) / "src"
    src.mkdir()
    (src / "m.py").write_text("def add(a, b):\n    return a + b\n\ndef add2(a, b):\n    return a + b\n")
    (Path(t) / "secret").write_text("return a + b")

    def run(**change):
        d = copy.deepcopy(good)
        d["flows"][0]["steps"][0].update(change)
        return d, *check(d, src)

    d, broken, unproven = run()
    assert not broken and not unproven and d["flows"][0]["steps"][0]["line"] == 2
    assert run(near=5)[0]["flows"][0]["steps"][0]["line"] == 5, "a repeated line must resolve to the nearest one"
    assert run(quote="return a - b")[2], "invented code must be reported"
    assert run(quote="")[2], "empty quote must not match"
    assert run(file="../secret")[2], "must not read outside the repo"
    assert run(to="zzz")[1] and run(to="a")[1], "bad nodes must break the flow"
    assert usable(run()[0], {}) and not usable(run()[0], {0: ["x"]}), "a broken flow must be dropped"
    assert not usable(run(quote="return a - b")[0], {}), "a flow the code does not support must be dropped"
    assert not only_documents(src), "code must count"
    docs = Path(t) / "docs"
    docs.mkdir()
    assert only_documents(docs), "an empty repo has no flow"
    (docs / "README.md").write_text("hi")
    assert only_documents(docs), "documents alone have no flow"
    (docs / "etl.sql").write_text("select 1")
    assert not only_documents(docs), "SQL can hold a flow, so Claude must decide"
    d = copy.deepcopy(good)
    d["flows"][0]["steps"].append({**step, "from": "c", "to": "a"})
    d["nodes"].append({"id": "c", "file": ""})
    assert check(d, src)[0], "a step must start where an earlier one arrived"

assert link_template("git@ssh.bitbucket.org:org/r.git", "c1") == "https://bitbucket.org/org/r/src/c1/{file}#lines-{line}"
assert link_template("https://user:tok@github.com/o/r.git", "c1", "sub/") == "https://github.com/o/r/blob/c1/sub/{file}#L{line}"
assert link_template("", "c1") == ""
long = "how the server handles a pasted link when it is "
assert page_name("r", "", long + "new") != page_name("r", "", long + "cached"), "a long focus must not reuse the page of another one"
assert page_name("r", "", "a+b") != page_name("r", "", "a b") and page_name("r", "x", "") != page_name("r", "", "x")
assert page_name("r", "", "Checkout") == page_name("r", "", "checkout"), "the same focus must reuse its page"
assert page_name("r", "feat/x", "") == "r-feat-x", "pages without a focus keep their name"
assert "</script><b>" not in render({"x": "</script><b>"})
BB = "git@ssh.bitbucket.org:org/r.git"
for link, want in {
    "https://bitbucket.org/org/r/src/master/": (BB, "r", ["master"]),
    "https://bitbucket.org/org/r/branch/task/DATA-1": (BB, "r", ["task/DATA-1"]),
    "https://bitbucket.org/org/r/src/abc123/main.py?at=task%2FDATA-1#lines-3": (BB, "r", ["task/DATA-1"]),
    "git clone https://me@bitbucket.org/org/r.git": (BB, "r", []),
    "git@bitbucket.org:org/r.git": (BB, "r", []),
    "https://github.com/o/r.js/tree/feat/x": ("https://github.com/o/r.js.git", "r.js", ["feat", "feat/x"]),
    "https://evil.com/bitbucket.org/org/r": None, "https://bitbucket.org.evil.com/o/r": None, "/etc": None, "https://github.com/-x/r": None,
}.items():
    assert parse_link(link) == want, (link, parse_link(link))
for link in ("https://bitbucket.org/org/r/pull-requests/5", "https://github.com/o/r/tree/--upload-pack=x"):
    try:
        parse_link(link)
    except SystemExit:
        continue
    raise AssertionError(link)

# the same commit and focus must show the saved page, anything else must ask Claude again
with tempfile.TemporaryDirectory() as t:
    repo, calls = Path(t) / "repo", []
    repo.mkdir()

    def commit(text):
        (repo / "m.py").write_text(text)
        for c in (["init", "-q"], ["add", "."], ["-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-qm", "x"]):
            subprocess.run(["git", *c], cwd=repo, check=True)

    def explain_repo(focus=None, refresh=False):
        n = len(calls)
        path = explain.generate(argparse.Namespace(source=str(repo), focus=focus, claude="", model="", refresh=refresh), say=lambda _: None)
        return path, len(calls) > n

    explain.OUT = Path(t) / "out"
    explain.ask = lambda *_: calls.append(1) or {**copy.deepcopy(good), "no_flow": "", "summary": ""}
    commit("return a + b")
    first, asked = explain_repo()
    assert asked and explain_repo() == (first, False), "the same commit must reuse the page"
    long = "a focus that is much longer than forty characters, "
    assert explain_repo(long + "one")[1] and explain_repo(long + "two")[1], "another focus must not reuse the page"
    assert not explain_repo(long + "one")[1], "two long focuses must not overwrite each other"
    assert explain_repo(refresh=True)[1], "--refresh must make a new page"
    commit("return a + b  # new")
    assert explain_repo()[1], "a new commit must make a new page"
print("ok")
