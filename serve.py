#!/usr/bin/env python3
"""Web page for the explainer: paste a Bitbucket or GitHub link, get the animated page.

  serve.py [--port 8765] [--claude claude] [--model sonnet]

Only this computer can open it. It has no login, and it reads private repos with your SSH key and your Claude account,
so do not put it on a network as it is.
"""
import argparse, json, re, threading, time, uuid, webbrowser
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import unquote, urlsplit

from explain import CLAUDE, OUT, generate, has_claude, parse_link, render

JOBS, LOCK = {}, threading.Lock()  # ponytail: in memory, lost on restart; finished pages stay in OUT
POOL = ThreadPoolExecutor(2)


def run(job, args):
    try:
        job["page"] = generate(args, say=job["log"].append, reuse=True).stem
    except (SystemExit, Exception) as e:
        job["error"] = str(e) or type(e).__name__


def start(link, focus, no_llm, args):
    """Queue one link. The same request while it is still running gives the same job."""
    if not parse_link(link):  # only these two sites, never a local path or another server
        raise SystemExit("Paste a link to a Bitbucket or GitHub repo, for example https://bitbucket.org/team/repo")
    with LOCK:
        for i, j in JOBS.items():
            if j["key"] == (link, focus, no_llm) and not (j["page"] or j["error"]):
                return i
        i = uuid.uuid4().hex
        JOBS[i] = {"key": (link, focus, no_llm), "log": [], "page": None, "error": None, "start": time.time()}
    POOL.submit(run, JOBS[i], argparse.Namespace(source=link, focus=focus, no_llm=no_llm, claude=args.claude, model=args.model))
    return i


def repos():
    for p in sorted(OUT.glob("*.json"), key=lambda p: -p.stat().st_mtime):
        d = json.loads(p.read_text())
        yield {"id": p.stem, "summary": d["summary"], "flows": len(d["flows"]), "commit": d["repo"]["commit"], "code_only": d.get("made_from") == "code"}


class Handler(BaseHTTPRequestHandler):
    def reply(self, code, body, kind="application/json"):
        body = (body if isinstance(body, str) else json.dumps(body)).encode()
        self.send_response(code)
        self.send_header("Content-Type", f"{kind}; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Frame-Options", "DENY")
        self.end_headers()
        self.wfile.write(body)

    def local(self):
        """Refuse other host names, so another website cannot reach this server through a fake DNS name."""
        ok = urlsplit("//" + self.headers.get("Host", "")).hostname in ("127.0.0.1", "localhost")
        if not ok:
            self.reply(403, {"error": "Open this page as http://localhost"})
        return ok

    def do_GET(self):
        if not self.local():
            return
        path = unquote(urlsplit(self.path).path)
        if path == "/":
            return self.reply(200, render({"repos": list(repos()), "claude": has_claude(self.server.args.claude)}, "home.html"), "text/html")
        if (m := re.fullmatch(r"/r/([\w.-]+)", path)) and (file := OUT / f"{m[1]}.json").is_file():
            return self.reply(200, render({**json.loads(file.read_text()), "home": True}), "text/html")
        if (m := re.fullmatch(r"/api/jobs/(\w+)", path)) and (j := JOBS.get(m[1])):
            return self.reply(200, {k: j[k] for k in ("log", "page", "error")} | {"seconds": int(time.time() - j["start"])})
        self.reply(404, {"error": "Not found. If the explainer was restarted, paste the link again."})

    def do_POST(self):
        if not self.local():
            return
        # A page on another site cannot send this content type without permission, so it cannot start jobs.
        size = int(self.headers.get("Content-Length") or 0)
        if self.path != "/api/explain" or self.headers.get_content_type() != "application/json" or size > 5000:
            return self.reply(400, {"error": "Bad request"})
        try:
            d = json.loads(self.rfile.read(size))
            self.reply(200, {"id": start(str(d["link"]).strip(), str(d.get("focus") or "").strip()[:200], d.get("no_llm") is True, self.server.args)})
        except SystemExit as e:
            self.reply(400, {"error": str(e)})
        except (ValueError, KeyError, TypeError):
            self.reply(400, {"error": "Bad request"})

    def log_message(self, *_):
        pass


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--port", type=int, default=8765)
    p.add_argument("--claude", default=CLAUDE, help="Claude command to use, which decides the login (default: %(default)s)")
    p.add_argument("--model", default="sonnet")
    p.add_argument("--no-open", action="store_true")
    args = p.parse_args()
    server = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    server.args = args
    url = f"http://localhost:{args.port}"
    print(f"Open {url}  (Ctrl+C to stop)", flush=True)
    if not args.no_open:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
