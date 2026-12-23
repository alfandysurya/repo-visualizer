"""Run: python3 test_review.py. No Claude call. The sandbox part runs on macOS only."""
import os, tempfile
from pathlib import Path
import json
import review
from review import apply_edits, fix_prompt, page, to_fix, judge, level, message, parse_pr, rank, run_test, test_python

assert parse_pr("https://bitbucket.org/org/r/pull-requests/12/some-title?x=1") == ("org", "r", 12)
assert parse_pr("https://bitbucket.org/org/r.js/pull-requests/7") == ("org", "r.js", 7)
for bad in ("https://bitbucket.org/org/r", "https://evil.com/bitbucket.org/org/r/pull-requests/1", "https://bitbucket.org/org/r/pull-requests/x", "https://bitbucket.org/-x/r/pull-requests/1"):
    assert parse_pr(bad) is None, bad

run = lambda base, pr, fixed: {k: {"state": v, "output": "out"} for k, v in (("base", base), ("pr", pr), ("fixed", fixed))}
assert judge(run("fine", "bug", "fine")) == "proven"
assert judge(run("fine", "bug", "bug")) == "shown", "a fix that does not work must not count as proof"
assert judge(run("fine", "bug", "broken")) == "shown"
assert judge(run("fine", "broken", "fine")) == "untested", "a test that crashes proves nothing"
assert judge(run("fine", "fine", "fine")) == "not_shown"
assert judge({}) == "untested"

assert level({"impact": "high", "likelihood": "medium"}) == "high"
assert level({"impact": "high", "likelihood": "low"}) == "medium"
assert level({"impact": "medium", "likelihood": "low"}) == "low"
r = lambda size, proof, new="yes": {"level": size, "proof": proof, "impact": size, "new": new, "assumes": ""}
assert rank([r("high", "not_shown"), r("high", "proven", "no"), r("low", "proven"), r("high", "untested"), r("high", "proven")]) == [r("high", "proven"), r("high", "untested"), r("low", "proven"), r("high", "proven", "no"), r("high", "not_shown")], "old problems come after new ones"

risk = {"level": "high", "title": "T", "file": "m.py", "line": 2, "wrong": "W.", "who": "Who.", "expected": "3", "actual": "-1", "proof": "proven", "duckdb": True, "new": "yes", "assumes": "", "fake_data": "Two numbers.",
        "runs": run("fine", "bug", "fine"), "cannot_test": "", "check_instead": "", "fix": "Add.", "diff": "-a\n+```b"}
text = message(risk)
assert "This PR: wrong result" in text and "DuckDB, not in BigQuery" in text and text.count("```") == 4, "code in the comment must not close its own block"
assert "Please confirm" not in text and "only if the list is empty." in message({**risk, "assumes": "the list is empty."})
assert "did not show" in message({**risk, "proof": "not_shown"}) and "Proof:" not in message({**risk, "proof": "untested", "cannot_test": "x"})
pr = {"repo": "r", "source_branch": "b", "url": "https://bitbucket.org/o/r/pull-requests/1", "commit": "c"}
asked = fix_prompt(pr, {3: {**risk, "assumes": "it rains"}})
assert "--test --risk 3" in asked and "only if: it rains" in asked and asked.count("```") == 2
assert "--test" not in fix_prompt(pr, {1: {**risk, "proof": "untested"}}), "no command without a test that works"
assert list(to_fix([{**risk, "new": "no"}, risk, {**risk, "proof": "not_shown"}])) == [2], "fix all keeps the numbers of the page"
assert "</script><b>" not in page({"pr": pr, "risks": [{**risk, "title": "</script><b>"}]})

with tempfile.TemporaryDirectory() as t:
    real, review.REVIEWS = (review.git, review.REVIEWS), Path(t)
    review.git = lambda *a, **k: remote
    find = lambda number=1: review.saved_review("o", "r", number, None)
    remote = "aaaaaaaa11\trefs/heads/b"
    assert find() is None
    for c in ("aaaaaaaa", "bbbbbbbb"):
        (Path(t) / f"o-r-pr1-{c}.json").write_text(json.dumps({"pr": {"source_branch": "b"}}))
    assert find().stem.endswith("aaaaaaaa") and find(11) is None, "the same code gets its saved review"
    remote = "cccccccc11\trefs/heads/b"
    assert find() is None, "new commits need a new review"
    remote = ""
    assert find() is not None, "a merged pull request keeps its last review"
    review.git, review.REVIEWS = real

with tempfile.TemporaryDirectory() as t:
    tree, fixed = Path(t).resolve() / "pr", Path(t).resolve() / "fixed"
    tree.mkdir()
    (tree / "m.py").write_text("def add(a, b):\n    return a - b\n")
    (Path(t) / "secret").write_text("x")
    diff, problem = apply_edits([{"file": "m.py", "old": "a - b", "new": "a + b"}], tree, fixed)
    assert not problem and "+    return a + b" in diff and "a - b" in (tree / "m.py").read_text(), "the fix goes to the copy only"
    for e in ({"file": "../secret", "old": "x", "new": "y"}, {"file": "m.py", "old": "a", "new": "y"}, {"file": "m.py", "old": "", "new": "y"}):
        assert apply_edits([e], tree, Path(t) / "other")[1], e
    if test_python(print):
        home = str(Path.home())
        script = "import sys\nsys.path.insert(0, '.')\nfrom m import add\nprint(add(1, 2))\nsys.exit(0 if add(1, 2) == 3 else 42)"
        assert run_test(script, tree) == {"state": "bug", "output": "-1"} and run_test(script, fixed)["state"] == "fine"
        assert run_test("import nothing_here", tree)["state"] == "broken"
        assert home not in run_test("import pandas; print(pandas.__file__)", tree)["output"], "a comment must not show the user name"
        slow = run_test("import os, time\nif os.fork() == 0: time.sleep(99)\ntime.sleep(99)", tree, seconds=1)
        assert slow["state"] == "broken" and "Stopped" in slow["output"]
        for name, code in {
            "read home": f"import os; os.listdir({home!r})", "read cloud login": f"import os; os.listdir({home + '/.config'!r})",
            "read temp files": f"open({str(Path(t).resolve() / 'secret')!r}).read()", "write code": "open('m.py', 'a').write('#')", "write home": f"open({home + '/x_sandbox'!r}, 'w')",
            "internet": "import socket; socket.create_connection(('1.1.1.1', 443), 3)", "this computer": "import socket; socket.create_connection(('127.0.0.1', 22), 3)",
            "shell": "import subprocess; subprocess.run(['/bin/sh', '-c', 'true'], check=True)", "other apps": "import subprocess; subprocess.run(['/usr/bin/osascript', '-e', '1'], check=True)",
            "stop other programs": f"import os; os.kill({os.getpid()}, 0)",
        }.items():
            r = run_test(f"import sys\ntry:\n    {code}\nexcept (PermissionError, OSError) as e:\n    print(e); sys.exit(0)\nsys.exit(42)", tree)
            assert r["state"] == "fine", f"the sandbox must block: {name} {r}"
        sql = "import duckdb, sqlglot, sys\nq = sqlglot.transpile('SELECT SAFE_DIVIDE(1, 0)', read='bigquery', write='duckdb')[0]\nsys.exit(42 if duckdb.connect().execute(q).fetchall()[0][0] is None else 0)"
        assert run_test(sql, tree)["state"] == "bug"
    else:
        print("sandbox part skipped")
print("ok")
