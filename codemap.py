"""Explain a Python repo from its code alone, without an LLM. Used by explain.py --no-llm.

The code is parsed, never run. It finds what starts the program (web routes, commands, scripts), follows the calls from
there, and stops at what the program reads, saves or sends. A call that cannot be identified for certain is left out, so a
page can have gaps but no guessed links. explain(src, name, focus) returns the same data that Claude returns in explain.py.
"""
import ast, functools, re, sys, tomllib, warnings
from pathlib import Path

MAX_FLOWS, MAX_STEPS, MAX_DEPTH = 6, 10, 9
SKIP = {"test", "tests", "testing", "docs", "doc", "node_modules", "venv", "site-packages", "vendor", "_vendor", "migrations"}
OTHER_CODE = {".js", ".jsx", ".ts", ".tsx", ".go", ".rs", ".java", ".kt", ".rb", ".php", ".cs", ".c", ".cc", ".cpp", ".swift", ".scala", ".sql", ".sh", ".ipynb"}
HTTP = {"get", "post", "put", "delete", "patch"}

# What a library call does. Only the libraries named here count, so an unknown library is left out instead of guessed.
SQL_LIBS = {"sqlite3", "aiosqlite", "psycopg", "psycopg2", "asyncpg", "pymysql", "MySQLdb", "mysql", "duckdb", "sqlalchemy", "flask_sqlalchemy", "sqlmodel"}
DB = {  # library: (calls that change data, calls that read it)
    **dict.fromkeys(("sqlalchemy", "flask_sqlalchemy", "sqlmodel"), (
        {"add", "add_all", "commit", "delete", "merge", "bulk_save_objects", "bulk_insert_mappings"},
        {"query", "scalars", "scalar", "get", "exec", "filter_by", "get_or_404", "first_or_404"})),
    "django": ({"save", "delete", "create", "bulk_create", "bulk_update", "update", "get_or_create", "update_or_create"},
               {"get", "filter", "all", "exclude", "count", "exists", "first", "last", "aggregate", "values", "values_list", "order_by"}),
    **dict.fromkeys(("pymongo", "motor"), (
        {"insert_one", "insert_many", "update_one", "update_many", "delete_one", "delete_many", "replace_one", "bulk_write"},
        {"find", "find_one", "aggregate", "count_documents", "distinct"})),
    "redis": ({"set", "setex", "delete", "hset", "lpush", "rpush", "sadd", "zadd", "incr", "expire", "publish", "xadd"},
              {"get", "mget", "hget", "hgetall", "lrange", "smembers", "zrange", "exists", "lpop", "rpop", "blpop"}),
}
WEB = {"requests", "httpx", "aiohttp", "urllib3"}
MODELS = {"openai", "anthropic", "ollama", "cohere", "mistralai", "litellm"}
OS_WRITES = {"os.remove", "os.unlink", "os.rename", "os.replace", "shutil.copy", "shutil.copy2", "shutil.copyfile", "shutil.copytree", "shutil.move", "shutil.rmtree"}
COMMANDS = {"subprocess.run", "subprocess.Popen", "subprocess.call", "subprocess.check_call", "subprocess.check_output", "os.system",
            "asyncio.create_subprocess_exec", "asyncio.create_subprocess_shell"}
FILE_WRITES, FILE_READS = {"write_text", "write_bytes", "to_csv", "to_parquet", "to_excel"}, {"read_text", "read_bytes"}  # names used by pathlib and pandas only
BACKGROUND = {"submit", "add_task", "to_thread", "run_in_executor", "Thread", "Process", "Timer", "add_job", "enqueue"}
SQL = re.compile(r"\s*(?:WITH\b.*?\)\s*)?(SELECT|INSERT|UPDATE|DELETE|REPLACE|CREATE|DROP|ALTER|TRUNCATE|MERGE)\b", re.I | re.S)
SECRET = re.compile(r"passw|secret|token|api_?key|credential", re.I)


def once(method):
    """Remember answers. While another question is still open the answer can be "not sure" only because of that, so it is not kept."""
    @functools.wraps(method)
    def ask(self, *args):
        key = (method.__name__, *(a if isinstance(a, str) else id(a) for a in args))
        if key in self.known:
            return self.known[key]
        if key in self.busy:  # the code goes around in a circle
            return None
        first = not self.busy
        self.busy.add(key)
        try:
            got = method(self, *args)
        finally:
            self.busy.discard(key)
        if first:
            self.known[key] = got
        return got
    return ask


class Func:
    """A function, or the top level of a script (node is then the module or its __main__ block)."""
    def __init__(self, file, name, node, cls=None, outer=None):
        self.file, self.name, self.node, self.cls, self.outer = file, name, node, cls, outer
        self.id, self.inner, self.names = f"{file}:{name}", {}, None
        self.is_def = isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        self.short = name.split(".")[-1]


class Class:
    def __init__(self, file, node):
        self.file, self.name, self.node, self.methods = file, node.name, node, {}


class File:
    def __init__(self, path, tree, lines):
        self.path, self.tree, self.lines, self.funcs, self.classes, self.names = path, tree, lines, {}, {}, None
        self.main = None


def inside(node, skip_first=False):
    """All nodes of one body, in the order they run, without the bodies of functions and classes defined in it."""
    if not skip_first:
        yield node
    kids = list(ast.iter_child_nodes(node))
    if isinstance(node, (ast.ListComp, ast.SetComp, ast.GeneratorExp, ast.DictComp)):
        kids.sort(key=lambda k: not isinstance(k, ast.comprehension))
    for kid in kids:
        if not isinstance(kid, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)):
            yield from inside(kid)


def body(func):
    if func.is_def or isinstance(func.node, ast.If):
        return func.node.body
    return [s for s in func.node.body if not is_main(s)]


def is_main(node):
    return isinstance(node, ast.If) and "__name__" in ast.unparse(node.test) and "__main__" in ast.unparse(node.test)


def short(node, size=90):
    text = " ".join(ast.unparse(node).split())
    return text if len(text) <= size else text[:size - 1] + "…"


def human(name):
    """add_user -> Add user, parseLink -> Parse link"""
    text = " ".join(re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", name).replace("_", " ").split())
    return text[:1].upper() + text[1:] if text.isupper() else text[:1].upper() + text[1:].lower() if text else name


class Repo:
    def __init__(self, src):
        self.src, self.files, self.modules, self.busy = src, {}, {}, set()
        self.known, self.other = {}, 0
        for path in sorted(src.rglob("*")):
            rel = path.relative_to(src)
            if any(p.lower() in SKIP or p.startswith(".") for p in rel.parts[:-1]) or not path.is_file():
                continue
            self.other += path.suffix in OTHER_CODE
            if path.suffix != ".py" or re.match(r"(test_.*|.*_test|conftest|setup|noxfile)\.py$", path.name):
                continue
            text = path.read_text(errors="replace")
            try:
                with warnings.catch_warnings():
                    warnings.simplefilter("ignore")
                    tree = ast.parse(text)
            except (SyntaxError, ValueError, RecursionError, MemoryError):
                continue
            file = self.files[rel.as_posix()] = File(rel.as_posix(), tree, text.splitlines())
            self.define(file)
        self.children = {}  # class name: classes based on it
        for file in self.files.values():
            for c in file.classes.values():
                for base in c.node.bases:
                    self.children.setdefault(ast.unparse(base).split(".")[-1], []).append(c)
        for file in self.files.values():
            for name in self.module_names(file.path):
                self.modules.setdefault(name, []).append(file)

    # --- what the repo defines ---

    def define(self, file):
        def functions(nodes, prefix="", cls=None, outer=None):
            """Also looks inside if and try, where functions are often defined twice for different versions."""
            found = {}
            for n in nodes:
                if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    f = found[n.name] = Func(file, prefix + n.name, n, cls, outer)
                    f.id = f"{file.path}:{f.name}"
                    f.inner = functions(n.body, f"{f.name}.", cls, f)
                elif isinstance(n, (ast.If, ast.Try, ast.With)) and not is_main(n):
                    found.update(functions([k for k in ast.iter_child_nodes(n) if isinstance(k, ast.stmt)], prefix, cls, outer))
            return found
        file.funcs = functions(file.tree.body)
        for n in file.tree.body:
            if isinstance(n, ast.ClassDef):
                c = file.classes[n.name] = Class(file, n)
                c.methods = functions(n.body, f"{n.name}.", c)
            elif is_main(n):
                file.main = Func(file, "__main__", n)
                file.main.id = f"{file.path}:__main__"

    def module_names(self, path):
        """The names a file can be imported by: from the repo root, from src/, and from the folder its package is in."""
        parts = list(Path(path).with_suffix("").parts)
        root = len(parts) - 1
        while root and "/".join([*parts[:root], "__init__.py"]) in self.files:
            root -= 1
        if parts[-1] == "__init__":
            parts.pop()
        starts = {0, root} | ({parts.index("src") + 1} if "src" in parts else set())
        return {".".join(parts[s:]) for s in starts if parts[s:]}

    def module(self, name, importer):
        if name.split(".")[0] in sys.stdlib_module_names:
            return None
        found = self.modules.get(name, [])
        if len(found) > 1:  # the same name in two projects of one repo: take the one nearest to the file that imports it
            near = lambda f: sum(1 for _ in iter_common(f.path, importer.path))
            best = max(map(near, found))
            found = [f for f in found if near(f) == best]
        return found[0] if len(found) == 1 else None

    # --- what a name or expression refers to ---
    # A value is ("func", Func), ("class", Class), ("inst", Class), ("mod", File), ("ext", "requests.get") or None for "not sure".

    def imported(self, node, file):
        """Names that one import statement creates."""
        out = {}
        if isinstance(node, ast.Import):
            for a in node.names:
                name = a.name if a.asname else a.name.split(".")[0]
                target = self.module(name, file)
                out[a.asname or name] = ("mod", target) if target else ("ext", name)
            return out
        base = node.module or ""
        if node.level:
            folder = Path(file.path).parent
            for _ in range(node.level - 1):
                folder = folder.parent
            prefix = "/".join([*folder.parts, *filter(None, base.split("."))])
            at = lambda name: self.files.get("/".join(filter(None, [prefix, *name]))) if name else None
            target, sub = self.files.get(f"{prefix}.py") or at(["__init__.py"]), lambda n: at([n + ".py"]) or at([n, "__init__.py"])
        else:
            target, sub = self.module(base, file), lambda n: self.module(f"{base}.{n}", file)
        for a in node.names:
            if a.name == "*":
                continue
            if inner := sub(a.name):
                out[a.asname or a.name] = ("mod", inner)
            elif target:
                out[a.asname or a.name] = ("lazy", (target, a.name))
            else:
                out[a.asname or a.name] = None if node.level else ("ext", f"{base}.{a.name}")
        return out

    def collect(self, nodes, file):
        """Every name set in these nodes, with the expressions it is set to. None = set in a way we do not follow."""
        out = {}
        def put(target, value):
            if isinstance(target, ast.Name):
                out.setdefault(target.id, []).append(value)
            elif isinstance(target, (ast.Tuple, ast.List, ast.Starred)):
                for t in ast.walk(target):
                    if isinstance(t, ast.Name):
                        out.setdefault(t.id, []).append(None)
        for n in nodes:
            if isinstance(n, ast.Assign):
                for t in n.targets:
                    put(t, n.value)
            elif isinstance(n, ast.AnnAssign):
                put(n.target, ("type", n.annotation))
            elif isinstance(n, (ast.AugAssign, ast.For, ast.AsyncFor, ast.comprehension)):
                put(n.target, None)
            elif isinstance(n, ast.NamedExpr):
                put(n.target, n.value)
            elif isinstance(n, ast.withitem) and n.optional_vars:
                put(n.optional_vars, n.context_expr)
            elif isinstance(n, ast.ExceptHandler) and n.name:
                out.setdefault(n.name, []).append(None)
            elif isinstance(n, (ast.MatchAs, ast.MatchStar)) and n.name:
                out.setdefault(n.name, []).append(None)
            elif isinstance(n, (ast.Import, ast.ImportFrom)):
                for name, value in self.imported(n, file).items():
                    out.setdefault(name, []).append(("value", value))
        return out

    def names(self, scope):
        if scope.names is None:
            if isinstance(scope, File):
                scope.names = self.collect((n for s in scope.tree.body for n in inside(s)), scope)
            else:
                scope.names = self.collect((n for s in body(scope) for n in inside(s)), scope.file)
                if scope.is_def:
                    a = scope.node.args
                    plain = [*a.posonlyargs, *a.args]
                    defaults = dict(zip([p.arg for p in plain[::-1]], a.defaults[::-1])) | {p.arg: d for p, d in zip(a.kwonlyargs, a.kw_defaults) if d}
                    for p in [*plain, *a.kwonlyargs, a.vararg, a.kwarg]:
                        if p:
                            depend = self.depends(defaults.get(p.arg)) or (p.annotation and self.depends(p.annotation))
                            how = ("type", p.annotation) if p.annotation else ("made by", depend) if depend else None
                            scope.names.setdefault(p.arg, []).insert(0, how if p not in (a.vararg, a.kwarg) else None)
                    if scope.cls and not scope.outer and plain and "staticmethod" not in map(ast.unparse, scope.node.decorator_list):
                        kind = "class" if "classmethod" in map(ast.unparse, scope.node.decorator_list) else "inst"
                        scope.names[plain[0].arg] = [("value", (kind, scope.cls))]
        return scope.names

    @staticmethod
    def depends(node):
        """FastAPI: the function named in Depends(...), also inside Annotated[...]."""
        for n in ast.walk(node) if node else ():
            if isinstance(n, ast.Call) and ast.unparse(n.func).split(".")[-1] == "Depends" and n.args:
                return n.args[0]

    def lookup(self, name, scope):
        file = scope if isinstance(scope, File) else scope.file
        while isinstance(scope, Func):
            if name in scope.inner:
                return "func", scope.inner[name]
            if name in self.names(scope):
                return self.agree(scope, name)
            scope = scope.outer
        if name in file.funcs or name in file.classes:
            if name in self.names(file):
                return None
            return ("func", file.funcs[name]) if name in file.funcs else ("class", file.classes[name])
        if name in self.names(file):
            return self.agree(file, name)
        return ("ext", f"builtins.{name}") if name in ("open", "print") else None

    @once
    def agree(self, scope, name):
        """The value of a name, when everything it is set to says the same."""
        found = {self.set_to(w, scope) for w in self.names(scope)[name] if not (isinstance(w, ast.Constant) and w.value is None)}
        return found.pop() if len(found) == 1 else None

    def set_to(self, way, scope):
        if way is None:
            return None
        if not isinstance(way, tuple):
            return self.value(way, scope)
        how, what = way
        if how == "type":
            return self.typed(what, scope)
        if how == "made by":
            made = self.value(what, scope)
            return self.returned(made[1]) if made and made[0] == "func" else None
        if what and what[0] == "lazy":
            file, name = what[1]
            return self.lookup(name, file)
        return what

    def typed(self, node, scope):
        """The value described by a type hint."""
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            try:
                node = ast.parse(node.value, mode="eval").body
            except SyntaxError:
                return None
        if isinstance(node, ast.BinOp):  # X | None
            sides = [s for s in (node.left, node.right) if ast.unparse(s) != "None"]
            return self.typed(sides[0], scope) if len(sides) == 1 else None
        if isinstance(node, ast.Subscript):
            if ast.unparse(node.value).split(".")[-1] in ("Optional", "Annotated"):
                return self.typed(node.slice.elts[0] if isinstance(node.slice, ast.Tuple) else node.slice, scope)
            return None
        got = self.value(node, scope) if isinstance(node, (ast.Name, ast.Attribute)) else None
        return ("inst", got[1]) if got and got[0] == "class" else ("ext", got[1] + "()") if got and got[0] == "ext" else None

    @once
    def returned(self, func):
        """What a function gives back, when all its return and yield lines agree."""
        if func.node.returns and (got := self.typed(func.node.returns, func)):
            return got
        gives = [n.value for s in body(func) for n in inside(s) if isinstance(n, (ast.Return, ast.Yield)) and n.value]
        found = {self.value(v, func) for v in gives if not (isinstance(v, ast.Constant) and v.value is None)}
        return found.pop() if len(found) == 1 else None

    def value(self, node, scope):
        if isinstance(node, ast.Await):
            return self.value(node.value, scope)
        if isinstance(node, ast.Name):
            return self.lookup(node.id, scope)
        if isinstance(node, ast.Attribute):
            owner = self.value(node.value, scope)
            return self.attribute(owner, node.attr) if owner else None
        if isinstance(node, ast.Subscript):
            owner = self.value(node.value, scope)
            return ("ext", owner[1] + "[]") if owner and owner[0] == "ext" else None
        if isinstance(node, ast.Call):
            if isinstance(node.func, ast.Name) and node.func.id == "super" and isinstance(scope, Func) and scope.cls:
                return "super", scope.cls
            made = self.value(node.func, scope)
            if not made:
                return None
            kind, what = made
            return {"class": lambda: ("inst", what), "ext": lambda: ("ext", what + "()"), "func": lambda: self.returned(what)}.get(kind, lambda: None)()
        return None

    def attribute(self, owner, name, depth=0):
        kind, what = owner
        if kind == "ext":
            return "ext", f"{what}.{name}"
        if kind == "mod":
            got = self.lookup(name, what)
            return got if got and got[1] != f"builtins.{name}" else None
        if kind not in ("class", "inst", "super") or depth > 8:
            return None
        if kind != "super":
            if name in what.methods:
                own = kind == "inst" and name != "__init__" and self.replaced(what, name)
                return None if own else ("func", what.methods[name])
            if got := self.field(what, name):
                return got
        for base in what.node.bases:
            parent = self.value(base, what.file)
            if parent and parent[0] == "ext":
                return "ext", f"{parent[1]}.{name}"
            if parent and parent[0] == "class" and parent[1] is not what and (got := self.attribute(("inst", parent[1]), name, depth + 1)):
                return got
        return None

    def replaced(self, cls, name, depth=0):
        """True when a class based on this one has its own version of the method, so either of the two may run."""
        return depth < 5 and any(name in c.methods or self.replaced(c, name, depth + 1) for c in self.children.get(cls.name, []) if c is not cls)

    @once
    def field(self, cls, name):
        """The value of self.name, from every place in the class that sets it."""
        found = set()
        for m in cls.methods.values():
            me = m.node.args.args[0].arg if m.node.args.args else None
            for n in (n for s in m.node.body for n in inside(s)):
                targets = n.targets if isinstance(n, ast.Assign) else [n.target] if isinstance(n, ast.AnnAssign) else []
                if any(isinstance(t, ast.Attribute) and t.attr == name and isinstance(t.value, ast.Name) and t.value.id == me for t in targets):
                    if not (isinstance(n.value, ast.Constant) and n.value.value is None):
                        found.add(self.typed(n.annotation, m) if isinstance(n, ast.AnnAssign) else self.value(n.value, m))
        return found.pop() if len(found) == 1 else None

    def constant(self, node, scope, depth=0):
        """The expression behind a name that is set once, so a query or address kept in a variable can be read."""
        while isinstance(node, ast.Name) and depth < 4:
            depth += 1
            ways = next((self.names(s)[node.id] for s in filter(None, (scope, getattr(scope, "file", None))) if node.id in self.names(s)), [])
            if len(ways) != 1 or isinstance(ways[0], tuple) or ways[0] is None:
                break
            node = ways[0]
        return node

    def text(self, node, scope):
        node = self.constant(node, scope)
        if isinstance(node, ast.Call) and node.args and ast.unparse(node.func).split(".")[-1] == "text":  # sqlalchemy.text("...")
            return self.text(node.args[0], scope)
        if isinstance(node, ast.JoinedStr):
            return "".join(v.value if isinstance(v, ast.Constant) else "{…}" for v in node.values)
        return node.value if isinstance(node, ast.Constant) and isinstance(node.value, str) else ""


def iter_common(a, b):
    for x, y in zip(a.split("/"), b.split("/")):
        if x != y:
            return
        yield x


# --- what a call does to the outside world ---

def effect(repo, call, scope):
    """(node id, label, kind, step title, changes data) for a call that reads, saves or sends something, else None."""
    name = call.func.attr if isinstance(call.func, ast.Attribute) else ""
    value = repo.value(call.func, scope)
    if value and value[0] != "ext":
        return None  # a function of this repo, whatever its name is
    full = value[1] if value else ""
    lib = full.split(".")[0].removesuffix("()")
    first = call.args[0] if call.args else None
    if name in ("execute", "executemany", "executescript", "fetch", "fetchrow", "fetchval", "read_sql", "raw") and first is not None:
        query = repo.text(first, scope)
        verb = SQL.match(query)
        if verb and (not value or lib in SQL_LIBS | {"django", "pandas", "flask"}):
            return database(verb[1].upper(), query)
        if lib in SQL_LIBS and name.startswith("exec"):
            return "database", "Database", "storage", "Run a database query", False
    if lib in DB:
        writes, reads = DB[lib]
        orm = {"django": ".objects" in full or name in ("save", "delete"), "flask_sqlalchemy": ".session" in full or ".query" in full}.get(lib, "()" in full or "[]" in full)
        if any(k.arg == "commit" and ast.unparse(k.value) == "False" for k in call.keywords):  # Django: form.save(commit=False) saves nothing yet
            return None
        if orm and name in writes | reads:
            label = "Redis" if lib == "redis" else "Database"
            about = re.search(r"\b([A-Z]\w*)\.(?:objects|query)\b", ast.unparse(call.func))
            what = f"{about[1]} records" if about else "Redis" if lib == "redis" else "the database"
            verb = "Delete from" if name.startswith("delete") else "Save to" if name in writes else "Read from"
            title = "Save the changes" if name == "commit" else f"{verb.split()[0]} {what}" if about else f"{verb} {what}"
            return label.lower(), label, "storage", title, name in writes
    if full == "builtins.open":
        mode = call.args[1] if len(call.args) > 1 else next((k.value for k in call.keywords if k.arg == "mode"), None)
        mode = "r" if mode is None else repo.text(mode, scope)
        return ("files", "Files", "storage", "Write a file" if set(mode) & set("wax+") else "Read a file", bool(set(mode) & set("wax+"))) if mode else None
    if name in FILE_WRITES or full in OS_WRITES:
        return "files", "Files", "storage", "Write a file" if name in FILE_WRITES else {"remove": "Delete", "unlink": "Delete", "rmtree": "Delete"}.get(name, "Move" if name in ("move", "rename", "replace") else "Copy") + " files", True
    if name in FILE_READS or lib == "pandas" and name.startswith("read_"):
        return "files", "Files", "storage", "Read a file", False
    if full in COMMANDS:
        command = repo.constant(first, scope) if first is not None else None
        if isinstance(command, (ast.List, ast.Tuple)) and command.elts:
            command = command.elts[0]
        word = (repo.text(command, scope) if command is not None else "").split()
        program = word[0].split("/")[-1] if word and "{" not in word[0] else ""
        return f"command {program}", f"{program} command" if program else "Another program", "external", f"Run {program or 'another program'}", False
    if lib in WEB and name in HTTP | {"request", "head"} or full == "urllib.request.urlopen":
        host = re.match(r"https?://([^/{}:@\s]+)", repo.text(first, scope) if first is not None else "")
        label = host[1] if host else "Web service"
        sends = name in HTTP - {"get"} or name == "urlopen" and (len(call.args) > 1 or any(k.arg == "data" for k in call.keywords))
        return f"web {label}", label, "external", "Send data over the web" if sends else "Send a web request" if name == "request" else "Get data over the web", sends
    if lib in MODELS and name in ("create", "generate", "stream", "parse", "chat", "completion", "acompletion", "complete"):
        return f"model {lib}", f"{lib.capitalize()} model", "model", "Ask the AI model", False
    if lib == "smtplib" and name in ("send_message", "sendmail"):
        return "email", "Email server", "external", "Send an email", True
    if lib == "boto3" and re.match(r"(put|upload|delete|send|publish|get|download|list|query|scan|invoke)_?", name) and "()" in full:
        reads = re.match(r"get|download|list|query|scan", name)
        return "aws", "AWS", "external", human(name), not reads
    if full == "builtins.print" and not any(k.arg == "file" for k in call.keywords):
        return "user", "User", "person", "Print a message", False
    return None


def database(verb, query):
    table = re.search({"SELECT": r"\bFROM\s+", "DELETE": r"\bFROM\s+", "INSERT": r"\bINTO\s+", "REPLACE": r"\bINTO\s+", "UPDATE": r"\bUPDATE\s+"}.get(verb, r"\bTABLE\s+(?:IF\s+(?:NOT\s+)?EXISTS\s+)?") + r"[\"`\[]?([\w.]+)", query, re.I)
    words = {"SELECT": "Read", "INSERT": "Add to", "REPLACE": "Add to", "UPDATE": "Change", "DELETE": "Delete from", "CREATE": "Create", "DROP": "Remove"}.get(verb, "Change")
    return "database", "Database", "storage", f"{words} {table[1] if table else 'the database'}", verb != "SELECT"


# --- what starts the program ---

def entries(repo):
    """[(Func, kind of node, flow name, what starts it, what is sent)], without duplicates. The first way found to start a function wins."""
    found = {}
    def add(func, kind, name, trigger, sent):
        found.setdefault(func.id, (func, kind, name, trigger, sent))
    for name, target in scripts(repo.src).items():
        module, _, attr = target.partition(":")
        file = next(iter(repo.modules.get(module, [])), None)
        got = repo.lookup(attr.split(".")[0].strip(), file) if file and attr else None
        if got and got[0] == "func":
            add(got[1], "endpoint", name, f"Someone runs the command {name}.", name)
    for file in repo.files.values():
        every = [*file.funcs.values(), *(m for c in file.classes.values() for m in c.methods.values())]
        every += [i for f in every for i in f.inner.values()]  # routes are often made inside create_app()
        for f in every:
            for d in f.node.decorator_list:
                call = d if isinstance(d, ast.Call) else None
                how = (call.func if call else d)
                how = how.attr if isinstance(how, ast.Attribute) else getattr(how, "id", "")
                path = repo.text(call.args[0], file) if call and call.args else ""
                if how in HTTP | {"route", "websocket", "api_route"} and call and (path.startswith("/") or path == "" and call.args):
                    owner = repo.constant(call.func.value, f.outer or file) if isinstance(call.func, ast.Attribute) else None
                    path = (prefix(repo, owner, file) + path) or "/"
                    verbs = next((ast.literal_eval(k.value) for k in call.keywords if k.arg == "methods" and is_literal(k.value)), None)
                    address = f"{'/'.join(map(str, verbs or ['GET'])) if how in ('route', 'api_route') else how.upper()} {path}"
                    add(f, "endpoint", address, f"A request comes in at {address}.", address)
                elif how == "command":
                    name = path or f.short.replace("_", "-").removesuffix("-command")
                    add(f, "endpoint", name, f"Someone runs the command {name}.", name)
                elif how in ("scheduled_job", "periodic_task", "repeat_every", "cron"):
                    add(f, "trigger", human(f.short), "It runs on a schedule.", short(call) if call else "")
                elif how in ("task", "shared_task"):
                    add(f, "trigger", human(f.short), "A background task is started.", "")
            if f.short == "lambda_handler":
                add(f, "trigger", human(f.short), "AWS Lambda receives an event.", "event")
        for c in file.classes.values():
            if any(ast.unparse(b).endswith("HTTPRequestHandler") for b in c.node.bases):
                for name, m in c.methods.items():
                    if name.startswith("do_"):
                        add(m, "endpoint", f"{name[3:]} request", f"A {name[3:]} request comes in.", f"{name[3:]} request")
        if file.path.endswith("urls.py"):
            for n in ast.walk(file.tree):
                if isinstance(n, ast.Call) and ast.unparse(n.func).split(".")[-1] in ("path", "re_path") and len(n.args) > 1:
                    view, address = n.args[1], "/" + repo.text(n.args[0], file)
                    if isinstance(view, ast.Call) and ast.unparse(view.func).endswith(".as_view"):
                        got = repo.value(view.func.value, file)
                        for verb in HTTP if got and got[0] == "class" else ():
                            if verb in got[1].methods:
                                add(got[1].methods[verb], "endpoint", f"{verb.upper()} {address}", f"A request comes in at {verb.upper()} {address}.", f"{verb.upper()} {address}")
                    elif (got := repo.value(view, file)) and got[0] == "func":
                        add(got[1], "endpoint", address, f"A request comes in at {address}.", address)
    imported = {id(v[1][0] if v[0] == "lazy" else v[1]) for f in repo.files.values() for n in ast.walk(f.tree) if isinstance(n, (ast.Import, ast.ImportFrom))
                for v in repo.imported(n, f).values() if v and v[0] in ("mod", "lazy")}
    for file in repo.files.values():
        run = f"python3 {file.path}"
        if file.main:
            calls = [n for s in file.main.node.body for n in inside(s) if isinstance(n, ast.Call)]
            got = [v for v in (repo.value(c.func, file.main) for c in calls) if v and v[0] == "func"]
            start = got[0][1] if len(got) == 1 else file.main
            add(start, "endpoint", Path(file.path).name, f"Someone runs {run}.", run)
        elif id(file) not in imported and not file.path.endswith("__init__.py"):  # a plain script, without a __main__ block
            top = Func(file, "script", file.tree)
            top.id = f"{file.path}:script"
            add(top, "endpoint", Path(file.path).name, f"Someone runs {run}.", run)
    return list(found.values())


def is_literal(node):
    try:
        return isinstance(ast.literal_eval(node), (list, tuple, set))
    except ValueError:
        return False


def prefix(repo, owner, file):
    """The start of the address that a Blueprint(url_prefix=...) or APIRouter(prefix=...) in the same file adds."""
    return next((repo.text(k.value, file) for k in owner.keywords if k.arg in ("url_prefix", "prefix")), "").rstrip("/") if isinstance(owner, ast.Call) else ""


def scripts(src):
    """Command names from pyproject.toml, setup.cfg and setup.py, as {command: "module:function"}."""
    out = {}
    try:
        data = tomllib.loads((src / "pyproject.toml").read_text(errors="replace"))
        for table in (data.get("project", {}).get("scripts"), data.get("tool", {}).get("poetry", {}).get("scripts")):
            out |= {k: v for k, v in (table or {}).items() if isinstance(v, str)}
    except (OSError, ValueError, AttributeError):
        pass
    for name in ("setup.cfg", "setup.py"):
        if (src / name).is_file():
            text = (src / name).read_text(errors="replace")
            text = text[text.find("console_scripts"):] if "console_scripts" in text else ""
            out |= dict(re.findall(r"^[\s\[\"']*([\w.-]+)\s*=\s*([\w.]+:\w+)", re.sub(r"[\[,]", "\n", text), re.M))
    return out


# --- follow the calls ---

def calls(repo, func):
    """[(call, "func" or "effect", what)] for the calls in one function that we are sure about, in the order they run."""
    out, seen = [], set()
    def visit(node):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)):
            return
        if not isinstance(node, ast.Call):
            kids = list(ast.iter_child_nodes(node))
            if isinstance(node, (ast.ListComp, ast.SetComp, ast.GeneratorExp, ast.DictComp)):
                kids.sort(key=lambda k: not isinstance(k, ast.comprehension))
            for k in kids:
                visit(k)
            return
        visit(node.func)  # the calls before the dot run first, then the arguments, then this call
        for a in [*node.args, *(k.value for k in node.keywords)]:
            visit(a)
        got = repo.value(node.func, func)
        if got and got[0] == "class":  # making an object runs its __init__
            got = repo.attribute(("inst", got[1]), "__init__")
        if got and got[0] == "func":
            return out.append((node, "func", got[1]))
        name = node.func.attr if isinstance(node.func, ast.Attribute) else getattr(node.func, "id", "")
        if name in ("delay", "apply_async") and isinstance(node.func, ast.Attribute) and (task := repo.value(node.func.value, func)) and task[0] == "func":
            return out.append((node, "later", task[1]))
        if name in BACKGROUND:
            for a in [*node.args, *(k.value for k in node.keywords if k.arg in ("target", "function", "func"))]:
                if (job := repo.value(a, func) if isinstance(a, (ast.Name, ast.Attribute)) else None) and job[0] == "func":
                    return out.append((node, "later", job[1]))
        inner = node.func.value if isinstance(node.func, ast.Attribute) else None
        while isinstance(inner, (ast.Attribute, ast.Await, ast.Subscript)):
            inner = inner.value
        if id(inner) in seen:  # a.query(...).filter(...).all() is one trip to the database, not three
            seen.add(id(node))
        elif what := effect(repo, node, func):
            seen.add(id(node))
            out.append((node, "effect", what))
    if func.is_def:
        for d in [*func.node.args.defaults, *filter(None, func.node.args.kw_defaults), *(p.annotation for p in func.node.args.args if p.annotation)]:
            made = repo.value(target, func.file) if (target := repo.depends(d)) else None
            if made and made[0] == "func":
                out.append((target, "func", made[1]))
    for s in body(func):
        visit(s)
    return out


def comment(func):
    """The author's own words about a function: its docstring, or the comment lines right above it."""
    text = ast.get_docstring(func.node) if not isinstance(func.node, ast.If) else ""
    if not text and func.is_def:
        above, i = [], min([func.node.lineno, *(d.lineno for d in func.node.decorator_list)]) - 2
        while i >= 0 and (m := re.match(r"\s*#+ ?(.*)", func.file.lines[i])):
            above.insert(0, m[1])
            i -= 1
        text = " ".join(above) if re.search(r"[a-z]{3}.* [a-z]", " ".join(above)) else ""
    text = " ".join(re.split(r"\n\s*\n|\n\s*---", text or "")[0].split())
    return text if len(text) <= 320 else text[:320].rsplit(" ", 1)[0] + "…"


def describe(func, inner):
    if text := comment(func):
        return text
    names = list(dict.fromkeys(f"{w.short}()" if k != "effect" else w[3][:1].lower() + w[3][1:] for _, k, w in inner))
    uses = [n for n in names if n.endswith("()") and n != "__init__()"][:4]
    does = [n for n in names if not n.endswith("()")][:3]
    facts = [f"It calls {', '.join(uses)}."] if uses else []
    facts += [f"In this function, the code does this: {', '.join(does)}."] if does else []
    return " ".join(["The code has no comment that says what this does.", *facts])


def given(call, func):
    """The arguments of a call, next to the names the function gives them."""
    names = [a.arg for a in [*func.node.args.posonlyargs, *func.node.args.args]] if func and func.is_def else []
    if names and func.cls and names[0] in ("self", "cls"):
        names = names[1:]
    out = []
    for i, a in enumerate(call.args):
        out.append((names[i] if i < len(names) and not isinstance(a, ast.Starred) else "", a))
    out += [(k.arg or "", k.value) for k in call.keywords]
    lines = []
    for name, a in out[:12]:
        text = "(hidden)" if SECRET.search(name) and isinstance(a, ast.Constant) else short(a)
        lines.append(f"{name} = {text}" if name and name != text else text)
    return "\n".join(lines)


def returns(func):
    if not func.is_def:
        return ""
    values = [n.value for s in func.node.body for n in inside(s) if isinstance(n, (ast.Return, ast.Yield)) and n.value]
    return "\n".join(list(dict.fromkeys(short(v) for v in values if ast.unparse(v) != "None"))[:3])


def label(func):
    if not func.is_def:
        return Path(func.file.path).name
    return human(func.cls.name if func.short == "__init__" else func.short)


def flow(repo, entry, nodes):
    """One flow: every step from the start, cut down to the ones that lead to something read, saved, sent or shown."""
    start, kind, name, trigger, sent = entry
    if ":script" in start.id and not calls(repo, start):
        return None
    steps, parent = [], []  # parent[i]: the step that has to come before step i
    def step(frm, to, title, changes, given_label, given_text, process, made, file, line, up, rank):
        for s in steps:
            if (s["from"], s["to"], s["title"]) == (frm, to, title):
                s["times"] += 1
                return None
        quote = file.lines[line - 1].strip() if line <= len(file.lines) else ""
        steps.append({"from": frm, "to": to, "title": title, "changes": changes, "sent": {"label": given_label if given_text else "No values are passed", "example": given_text}, "process": process,
                      "result": {"label": "Returns" if made else "Nothing is returned" if to in inside_calls or up is None else "The code does not show this", "example": made}, "file": file.path, "quote": quote, "near": line, "times": 1, "rank": rank})
        parent.append(up)
        return len(steps) - 1

    def node(func, kind="code"):
        address = f"{func.name}()" if func.is_def else ""
        nodes.setdefault(func.id, {"id": func.id, "label": label(func), "detail": address if len(address) <= 50 else f"{func.short}()"[:50],
                                   "description": comment(func) or f"{'Code' if func.is_def else 'A script'} in {func.file.path}.", "file": func.file.path, "kind": kind})
        if kind != "code":
            nodes[func.id]["kind"] = kind
        return func.id

    def follow(func, up, path):
        for call, how, what in inside_calls[func.id]:
            line = getattr(call.func, "end_lineno", call.lineno) if isinstance(call, ast.Call) else call.lineno
            if how == "effect":
                to, text, of, title, changes = what
                nodes.setdefault(to, {"id": to, "label": text, "detail": "", "description": {"storage": "Where the code keeps data.", "person": "Whoever starts it."}.get(of, "Something outside this repo that the code uses."), "file": "", "kind": of})
                rank = 0 if changes else 1 if of in ("external", "model") else 3 if of == "person" else 2
                step(func.id, to, title, changes, "Values in the code", given(call, None), "The code does this here: " + short(call, 200), "", func.file, line, up, rank)
                continue
            if what.id in path or len(path) > MAX_DEPTH:
                continue
            first = what.id not in inside_calls
            if first:
                inside_calls[what.id] = calls(repo, what)
            at = step(func.id, node(what), ("Start " + label(what).lower() + " in the background") if how == "later" else ("Create " + human(what.cls.name).lower() if what.short == "__init__" else label(what)),
                      False, "Values in the code", given(call, None if how == "later" else what) if isinstance(call, ast.Call) else "", describe(what, inside_calls[what.id]), returns(what), func.file, line, up, 4 if comment(what) else 5)
            if first and at is not None:
                follow(what, at, [*path, what.id])

    inside_calls = {start.id: calls(repo, start)}
    line = start.node.lineno if start.is_def or isinstance(start.node, ast.If) else next((c.lineno for c, *_ in inside_calls[start.id]), 1)
    nodes.setdefault("user", {"id": "user", "label": "User", "detail": "", "description": "Whoever starts it.", "file": "", "kind": "person"})
    source = "user"
    if kind == "trigger":
        source = "outside"
        nodes.setdefault(source, {"id": source, "label": "Outside event", "detail": "", "description": "What starts this code: a schedule, a queue or another system.", "file": "", "kind": "trigger"})
    step(source, node(start, "endpoint"), f"Start {name}" if kind != "trigger" else "Start the job", False, "What starts it", sent, describe(start, inside_calls[start.id]), returns(start), start.file, line, None, -1)
    follow(start, 0, [start.id])

    def chain(i):
        out = []
        while i is not None:
            out.append(i)
            i = parent[i]
        return out
    keep, shown = {0}, 0
    for i in sorted(range(1, len(steps)), key=lambda i: (steps[i]["rank"], len(chain(i)), i)):
        if steps[i]["rank"] == 3 and (shown or any(steps[k]["rank"] in (0, 1) for k in keep)):
            continue  # printed text counts only when it is the point of the program, and then once
        need = set(chain(i)) | keep
        if len(need) <= MAX_STEPS:
            shown += steps[i]["rank"] == 3
            keep = need
    kept = [steps[i] for i in sorted(keep)]
    if len(kept) < 2:
        return None
    end = next((s for s in reversed(kept) if s["changes"]), None)
    score = any(s["changes"] for s in kept) * 2 + any(s["rank"] in (0, 1, 2) for s in kept)
    for s in kept:
        if s.pop("times") > 1:
            s["process"] += " The code does this in more than one place."
        del s["rank"]
    left = len(steps) - len(kept)
    note = f" {left} more step{'s are' if left > 1 else ' is'} left out to keep this readable." if left else ""
    answer = returns(start)
    return score, {"name": name, "trigger": trigger,
                   "outcome": (f"The last step that changes or sends something is: {end['title']}." if end else "This flow only reads or computes. No place was found where it saves or sends something.") + note,
                   "final": {"label": "Returns" if answer else "", "example": answer}, "steps": kept}


STOP = set("the a an of and or for to in on how what when is it does do work works flow flows part code function show explain about with from this that".split())


def focused(repo, found, focus):
    """Starting points whose name, address or file has a word of the focus. A function named in the focus can be one too."""
    every = set(re.findall(r"[a-z0-9]+", focus.lower()))
    words = every - STOP or every
    known = {e[0].id for e in found}
    others = [f for file in repo.files.values() for f in [*file.funcs.values(), *(m for c in file.classes.values() for m in c.methods.values())] if f.id not in known]
    pool = found + [(f, "endpoint", f"{f.name}()"[:60], f"Other code calls {f.name}().", "") for f in others]
    def hits(e):
        text = f"{e[2]} {e[0].name} {re.sub(r'([a-z])([A-Z])', r'\1 \2', e[0].name)} {Path(e[0].file.path).stem}".lower()
        return sum(w in re.split(r"[^a-z0-9]+", text) or len(w) > 3 and w in text for w in words)
    best = max(map(hits, pool), default=0)
    return [e for e in pool if best and hits(e) == best]


def explain(src, name, focus=""):
    """The flows of a Python repo, in the same shape as Claude's answer. Raises SystemExit with a reason when there are none."""
    repo = Repo(src)
    if not repo.files:
        raise SystemExit(f"Without Claude this tool reads only Python, and {name} has no Python code that it can read.")
    found = entries(repo)
    if focus:
        found = focused(repo, found, focus)
        if not found:
            raise SystemExit(f"Nothing in {name} has a name like \"{focus}\". Without Claude, the focus must be a word from a function, file or address.")
    nodes, made = {}, []
    for e in found:
        if got := flow(repo, e, nodes):
            made.append(got)
    if not made:
        raise SystemExit(f"No start-to-end flow found in {name}. Without Claude this tool looks for Python web routes, commands and scripts. To explain a library, name one of its functions in the focus.")
    flows, seen, left = [], set(), list(made)
    while left and len(flows) < MAX_FLOWS:  # the ones that change something first, then the ones that show the most new parts
        new = lambda m: len({s["to"] for s in m[1]["steps"]} - seen)
        best = max(left, key=lambda m: (m[0], new(m)))
        left.remove(best)
        flows.append(best[1])
        seen |= {s["to"] for s in best[1]["steps"]}
    labels = [n["label"] for n in nodes.values()]
    for n in nodes.values():  # two functions with the same name: say which file each one is in
        if n["file"] and n["detail"] and labels.count(n["label"]) > 1 and len(where := f"{Path(n['file']).name}: {n['detail']}") <= 50:
            n["detail"] = where
    used = {s[k] for f in flows for s in f["steps"] for k in ("from", "to")}
    extra = f" It shows {len(flows)} of {len(made)} flows. Use the focus to see others." if len(made) > len(flows) else ""
    extra += f" Files in other languages were not read: {repo.other}." if repo.other else ""
    return {"summary": f"This page was made from the code alone, without Claude. It uses function names and the comments in the code, and leaves out calls it could not identify.{extra}",
            "nodes": [n for n in nodes.values() if n["id"] in used], "flows": flows, "made_from": "code"}
