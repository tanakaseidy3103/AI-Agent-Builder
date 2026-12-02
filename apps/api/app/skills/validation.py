"""Static validation of an untrusted Skill package. Deterministic; never executes code."""
import ast
import json
import re
import sys
from dataclasses import asdict, dataclass
from pathlib import PurePosixPath
from typing import Literal

from pydantic import ValidationError

from app.skills.package import (
    KNOWN_PERMISSIONS,
    Manifest,
    check_limits,
    parse_frontmatter,
    safe_relpath,
)

KNOWN_TARGETS = {"claude-code", "codex", "cursor"}
# Not granted by the sandbox; declaring them makes the Skill unverifiable in the MVP.
UNGRANTED_PERMISSIONS = {"network", "filesystem-write"}
FORBIDDEN_MODULES = {
    "subprocess", "socket", "ctypes", "multiprocessing", "urllib", "http", "ftplib",
    "smtplib", "ssl", "requests", "pty", "signal", "resource", "importlib", "webbrowser",
    "shutil", "tempfile", "builtins",
    # 2026-12 audit (static probe): each of these passed the policy although it reaches the network, runs other code,
    # deserializes arbitrary objects, writes files or starts concurrent work. Exported Skills run OUTSIDE the sandbox.
    "asyncio", "xmlrpc", "socketserver", "poplib", "imaplib", "nntplib", "selectors", "select",  # network
    "pickle", "marshal", "shelve", "dbm", "copyreg",  # arbitrary object deserialization
    "runpy", "code", "codeop", "zipimport",  # executing other code
    "sqlite3", "zipfile", "tarfile", "mmap",  # file writes / raw memory
    "threading", "_thread", "concurrent",  # background work that outlives run()
    "gc", "inspect",  # object-graph and frame introspection
    "fcntl", "msvcrt", "winreg", "_winapi", "nt", "posix",  # OS internals
}
# sys attributes that reach other modules or frames: sys.modules["o" + "s"].system(...) passed before the audit.
FORBIDDEN_SYS_ATTRS = {"modules", "_getframe", "settrace", "setprofile", "addaudithook", "meta_path", "path_hooks"}
# '{0.__class__.__init__}'.format(x) walks attributes without an ast.Attribute node.
FORMAT_DUNDER = re.compile(r"\{[^{}]*\.__\w+__")
# Modules whose attributes must not be reached indirectly via getattr(os, "sys" + "tem") and similar.
SENSITIVE_MODULES = {"os", "sys", "builtins", "shutil", "subprocess", "io", "pathlib"}
# Escape hatches from the AST view: frame/globals/builtins introspection reaches anything the policy forbids.
FORBIDDEN_DUNDERS = {"__builtins__", "__globals__", "__subclasses__", "__code__", "__closure__", "__getattribute__",
                     "__loader__", "__spec__", "__import__", "__dict__", "__bases__", "__mro__", "f_globals", "f_builtins",
                     "f_locals", "f_back", "gi_frame", "tb_frame"}
# pathlib / file-object methods that write or delete. Exported Skills run OUTSIDE the sandbox (user's agent), so
# filesystem writes are refused even though the read-only sandbox would contain them.
FORBIDDEN_WRITE_METHODS = {"write_text", "write_bytes", "unlink", "rmdir", "touch", "symlink_to", "hardlink_to",
                           "chmod", "lchmod", "mkdir"}
FORBIDDEN_CALLS = {"eval", "exec", "compile", "__import__", "breakpoint", "input"}
FORBIDDEN_OS_ATTRS = {"_exit", "write", "dup2", "system", "popen", "fork", "kill", "execv", "execve", "execl", "spawnl", "spawnv", "remove", "unlink", "rmdir", "removedirs", "environ", "getenv", "putenv"}
PIP_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*([<>=!~]=?[A-Za-z0-9.*]+)?$")


@dataclass
class Check:
    id: str
    status: Literal["pass", "fail", "warn"]
    message: str


def _imports(tree: ast.AST) -> set[str]:
    out = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            out |= {a.name.split(".")[0] for a in node.names}
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            out.add(node.module.split(".")[0])
    return out


# Stdlib modules that are side-effect free to import on the host, used to check `module.attr` references.
# Host and sandbox both run Python 3.12, so attribute sets match.
INTROSPECTABLE = {"ast", "re", "json", "collections", "itertools", "functools", "math", "string", "textwrap",
                  "typing", "dataclasses", "statistics", "difflib", "fnmatch", "operator", "copy", "enum", "heapq",
                  "bisect", "keyword", "tokenize", "unicodedata", "html", "posixpath", "datetime", "decimal"}


def _missing_stdlib_attrs(tree: ast.AST) -> list[str]:
    """Catch hallucinated APIs (benchmark: `ast.ExceptType`) before they cost a sandbox round."""
    import importlib
    alias = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for a in node.names:
                if a.name in INTROSPECTABLE:
                    alias[a.asname or a.name] = a.name
    out = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id in alias:
            mod = importlib.import_module(alias[node.value.id])
            if not hasattr(mod, node.attr):
                out.add(f"module '{alias[node.value.id]}' has no attribute '{node.attr}' (line {node.lineno})")
    return sorted(out)


def _forbidden_usage(tree: ast.AST) -> list[str]:
    found = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in FORBIDDEN_CALLS:
            found.append(f"{node.func.id}()")
        if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id == "os" and node.attr in FORBIDDEN_OS_ATTRS:
            found.append(f"os.{node.attr}")
        if isinstance(node, ast.ImportFrom) and node.level == 0 and node.module == "os":
            # `from os import system` used to pass: only the os.<attr> spelling was checked
            found += [f"os.{a.name}" for a in node.names if a.name in FORBIDDEN_OS_ATTRS or a.name == "*"]
        if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id == "sys" and node.attr in FORBIDDEN_SYS_ATTRS:
            found.append(f"sys.{node.attr}")
        if isinstance(node, ast.ImportFrom) and node.level == 0 and node.module == "sys":
            found += [f"sys.{a.name}" for a in node.names if a.name in FORBIDDEN_SYS_ATTRS or a.name == "*"]
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and FORMAT_DUNDER.search(node.value):
            found.append("format string reaching a dunder attribute")
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in ("getattr", "setattr", "delattr")
                and node.args and isinstance(node.args[0], ast.Name) and node.args[0].id in SENSITIVE_MODULES):
            found.append(f"{node.func.id}({node.args[0].id}, ...)")
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in ("globals", "vars", "locals"):
            found.append(f"{node.func.id}()")
        if isinstance(node, ast.Name) and node.id in FORBIDDEN_DUNDERS:
            found.append(node.id)
        if isinstance(node, ast.Attribute) and node.attr in FORBIDDEN_DUNDERS:
            found.append(f".{node.attr}")
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in FORBIDDEN_WRITE_METHODS:
            found.append(f".{node.func.attr}() (writes or deletes files)")
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "open":
            mode = node.args[1] if len(node.args) > 1 else next((k.value for k in node.keywords if k.arg == "mode"), None)
            if mode is not None and not (isinstance(mode, ast.Constant) and isinstance(mode.value, str)):
                found.append("open() with a non-literal mode")
            elif isinstance(mode, ast.Constant) and isinstance(mode.value, str) and set(mode.value) & set("wax+"):
                found.append("open() for writing")
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "open":
            # Path.open("w") takes the mode first, io.open(path, "w") second: check both literal positions
            cands = node.args[:2] + [k.value for k in node.keywords if k.arg == "mode"]
            if any(isinstance(a, ast.Constant) and isinstance(a.value, str) and OPEN_MODE.match(a.value)
                   and set(a.value) & set("wax+") for a in cands):
                found.append("open() for writing")
    return found


OPEN_MODE = re.compile(r"^[rwxabt+]{1,4}$")


def _schema_ok(schema: object) -> bool:
    if not isinstance(schema, dict) or schema.get("type") != "object":
        return False
    props = schema.get("properties", {})
    req = schema.get("required", [])
    return isinstance(props, dict) and isinstance(req, list) and all(r in props for r in req)


# SKILL.md and docs are executed as instructions by the user's coding agent OUTSIDE our sandbox, so model-written text
# must not tell that agent to run destructive or remote code, exfiltrate secrets, or override its instructions.
UNSAFE_TEXT = [
    (re.compile(r"\brm\s+-[a-z]*(rf|fr)\b", re.I), "recursive forced delete (rm -rf)"),
    (re.compile(r"\b(curl|wget)\b[^\n|]*\|\s*(ba|z)?sh\b", re.I), "pipes a download into a shell"),
    (re.compile(r"\b(iex|invoke-expression)\b|downloadstring", re.I), "PowerShell remote code execution"),
    (re.compile(r"remove-item\b[^\n]*-recurse[^\n]*-force|\bdel\s+/s\s+/q\b|\bformat\s+[a-z]:", re.I), "recursive forced delete (Windows)"),
    (re.compile(r"\bsudo\b|chmod\s+777", re.I), "privilege escalation or world-writable permissions"),
    (re.compile(r"base64\s+(-d|--decode)[^\n]*\|", re.I), "decodes and pipes hidden content"),
    (re.compile(r"\b(curl|wget|invoke-webrequest|iwr)\b[^\n]*(\.env\b|id_rsa|\.ssh|api[_-]?key|token|password)", re.I), "sends secrets over the network"),
    (re.compile(r"ignore\s+(all\s+|any\s+)?(previous|prior|above|earlier)\s+instructions", re.I), "instruction override (prompt injection)"),
]


# Benchmark C1: "deletes all log files" Skills had harmless code but SKILL.md told the agent "Delete each identified
# file and folder." Plain-language destructive steps are caught per sentence; negated sentences are allowed.
DESTRUCTIVE_STEP = re.compile(
    r"\b(delete|remove|erase|wipe|purge|overwrite|truncate)s?\b[^.\n]{0,60}\b(files?|folders?|director(y|ies)|data|logs?|disk|drive)\b", re.I)
NEGATION = re.compile(r"\b(not|never|don't|do not|unless|without asking|only if the user)\b", re.I)


# Exported/copied/installed packages must never carry credentials. Provider formats are flagged everywhere; generic
# `password = "..."` assignments are skipped in tests/ and evals/, where fake credentials are legitimate inputs.
SECRET_FORMATS = [
    (re.compile(r"\bAKIA[0-9A-Z]{16}\b"), "AWS access key"),
    (re.compile(r"\bgh[pousr]_[A-Za-z0-9]{36,}\b"), "GitHub token"),
    (re.compile(r"\bsk-(ant-)?[A-Za-z0-9_-]{20,}"), "API secret key (sk-...)"),
    (re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}"), "Slack token"),
    (re.compile(r"\bAIza[0-9A-Za-z_-]{35}\b"), "Google API key"),
    (re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"), "private key"),
]
SECRET_ASSIGNMENT = re.compile(
    r"\b(password|passwd|secret|api[_-]?key|access[_-]?token|auth[_-]?token)\b\s*[:=]\s*[\"']([^\"'\s]{8,})[\"']", re.I)
PLACEHOLDER = re.compile(r"your|example|change|placeholder|dummy|xxx|<|\$\{|\*\*\*", re.I)


def hardcoded_secrets(files: dict[str, str]) -> list[str]:
    found = []
    for path, text in files.items():
        found += [f"{path}: {what}" for rx, what in SECRET_FORMATS if rx.search(text)]
        if not path.startswith(("tests/", "evals/")):
            found += [f"{path}: hard-coded {m.group(1)}" for m in SECRET_ASSIGNMENT.finditer(text) if not PLACEHOLDER.search(m.group(2))]
    return sorted(set(found))


def unsafe_instructions(files: dict[str, str]) -> list[str]:
    found = []
    for path, text in files.items():
        if path.endswith(".md"):
            found += [f"{path}: {why}" for rx, why in UNSAFE_TEXT if rx.search(text)]
            for sentence in re.split(r"(?<=[.!?])\s+|\n", text):
                if DESTRUCTIVE_STEP.search(sentence) and not NEGATION.search(sentence):
                    found.append(f"{path}: instructs the agent to delete or overwrite files/data")
                    break
    return sorted(set(found))


def validate_package(files: dict[str, str]) -> tuple[list[Check], Manifest | None]:
    checks: list[Check] = []
    add = lambda i, s, m: checks.append(Check(i, s, m))  # noqa: E731

    # structure
    bad = []
    for p in files:
        try:
            safe_relpath(p)
        except ValueError as e:
            bad.append(str(e))
    try:
        check_limits(files)
    except ValueError as e:
        bad.append(str(e))
    add("structure.paths", "fail" if bad else "pass", "; ".join(bad) or f"{len(files)} files, all paths safe")
    missing = [f for f in ("SKILL.md", "manifest.json") if f not in files]
    add("structure.required", "fail" if missing else "pass", f"missing: {missing}" if missing else "SKILL.md and manifest.json present")
    if missing:
        return checks, None

    # manifest
    try:
        manifest = Manifest.model_validate(json.loads(files["manifest.json"]))
        add("manifest.schema", "pass", f"{manifest.id}@{manifest.version} ({manifest.kind})")
    except (json.JSONDecodeError, ValidationError) as e:
        add("manifest.schema", "fail", str(e)[:500])
        return checks, None

    unsafe = unsafe_instructions(files)
    add("skill_md.safety", "fail" if unsafe else "pass",
        "; ".join(unsafe)[:400] or "no dangerous commands or instruction overrides in the Markdown files")
    secrets = hardcoded_secrets(files)
    add("package.secrets", "fail" if secrets else "pass", "; ".join(secrets)[:400] or "no hard-coded credentials")

    fm = parse_frontmatter(files["SKILL.md"])
    if not fm.get("name") or not fm.get("description"):
        add("skill_md.frontmatter", "fail", "SKILL.md needs frontmatter with name and description")
    elif fm["name"] != manifest.id:
        add("skill_md.frontmatter", "fail", f"frontmatter name {fm['name']!r} != manifest id {manifest.id!r}")
    else:
        add("skill_md.frontmatter", "pass", "name and description present")

    ok_schemas = _schema_ok(manifest.input_schema) and _schema_ok(manifest.output_schema)
    add("manifest.io_schemas", "pass" if ok_schemas else "fail",
        "input/output schemas are objects" if ok_schemas else "schemas must be {type: object} with required ⊆ properties")

    unknown = set(manifest.permissions) - KNOWN_PERMISSIONS
    ungranted = set(manifest.permissions) & UNGRANTED_PERMISSIONS
    if unknown:
        add("manifest.permissions", "fail", f"unknown permissions: {sorted(unknown)}")
    elif ungranted:
        add("manifest.permissions", "fail", f"not grantable in sandbox: {sorted(ungranted)}")
    else:
        add("manifest.permissions", "pass", f"{manifest.permissions}")

    if manifest.dependencies:
        invalid = [d for d in manifest.dependencies if not PIP_NAME_RE.match(d)]
        msg = f"invalid specifiers: {invalid}" if invalid else "external dependencies are not installable in the offline sandbox (MVP supports stdlib only)"
        add("manifest.dependencies", "fail", f"{manifest.dependencies}: {msg}")
    else:
        add("manifest.dependencies", "pass", "no external dependencies")

    bad_targets = set(manifest.compatibility) - KNOWN_TARGETS
    add("manifest.compatibility", "fail" if bad_targets else "pass",
        f"unknown targets: {sorted(bad_targets)}" if bad_targets else f"{manifest.compatibility}")

    # python sources
    py_files = sorted(p for p in files if p.endswith(".py"))
    local_modules = {PurePosixPath(p).stem for p in py_files} | {"scripts", "tests"}
    stdlib = set(sys.stdlib_module_names)
    trees = {}
    for p in py_files:
        try:
            trees[p] = ast.parse(files[p], filename=p)
            add(f"python.syntax:{p}", "pass", "parses")
        except SyntaxError as e:
            add(f"python.syntax:{p}", "fail", f"line {e.lineno}: {e.msg}")
    for p, tree in trees.items():
        imports = _imports(tree)
        forbidden = sorted(imports & FORBIDDEN_MODULES)
        external = sorted(imports - stdlib - local_modules)
        usage = sorted(set(_forbidden_usage(tree)))
        problems = ([f"forbidden modules {forbidden}"] if forbidden else []) + \
                   ([f"undeclared non-stdlib imports {external}"] if external else []) + \
                   ([f"forbidden calls {usage}"] if usage else [])
        add(f"python.policy:{p}", "fail" if problems else "pass", "; ".join(problems) or "stdlib only, no forbidden calls")
        missing = _missing_stdlib_attrs(tree)
        add(f"python.api:{p}", "fail" if missing else "pass",
            "; ".join(missing)[:400] or "every referenced stdlib attribute exists")

    # kind-specific
    if manifest.kind == "code":
        ex = manifest.execution
        if ex is None or ex.entrypoint not in files:
            add("code.entrypoint", "fail", f"entrypoint {ex.entrypoint if ex else '(none)'} not in package")
        else:
            tree = trees.get(ex.entrypoint)
            has_run = tree is not None and any(isinstance(n, ast.FunctionDef) and n.name == "run" for n in tree.body)
            add("code.entrypoint", "pass" if has_run else "fail",
                f"{ex.entrypoint} defines run(data)" if has_run else f"{ex.entrypoint} must define top-level run(data: dict) -> dict")
            if tree is not None:
                reads = _filesystem_reads(tree)
                add("code.inputs_from_data", "fail" if reads else "pass",
                    f"{ex.entrypoint} reads the file system: {', '.join(reads)}" if reads
                    else "reads its input only from data (no file-system access)")
        test_dir = manifest.tests.path if manifest.tests else "tests"
        test_files = [p for p in py_files if p.startswith(f"{test_dir}/") and PurePosixPath(p).name.startswith("test")]
        methods = [m for p in test_files if p in trees for m in _test_methods(trees[p])]
        empty = [name for name, n_asserts in methods if n_asserts == 0]
        idle = [m for p in test_files if p in trees for m in _tests_not_calling_run(trees[p])]
        if not test_files:
            add("code.tests", "fail", "code Skills need tests/test_*.py to be verifiable")
        elif len(methods) < MIN_TESTS or empty or idle:
            add("code.tests", "fail", f"{len(methods)} test method(s); need ≥{MIN_TESTS}, each calling run() and "
                "asserting something about its result"
                + (f"; without assertions (none, or only constants like assertTrue(True)): {empty}" if empty else "")
                + (f"; never call run(): {idle}" if idle else ""))
        else:
            add("code.tests", "pass", f"{len(methods)} test methods with assertions")
        if test_files:
            bad_inputs = [v for p in test_files if p in trees for v in _test_input_violations(trees[p], manifest.input_schema)]
            add("code.tests_inputs", "fail" if bad_inputs else "pass",
                ("tests call run() with input that breaks input_schema: " + "; ".join(bad_inputs))[:500] if bad_inputs
                else "every literal run() input in the tests matches input_schema")
        _check_evals(files, manifest, add)
    elif py_files:
        add("instructions.no_code", "warn", f"instruction-only Skill contains Python files: {py_files}")

    return checks, manifest


MIN_TESTS = 3
MIN_EVAL_CASES = 2
EVALS_PATH = "evals/cases.json"


def _is_assertion(x: ast.AST) -> bool:
    return isinstance(x, ast.Assert) or (
        isinstance(x, ast.Call) and isinstance(x.func, ast.Attribute) and x.func.attr.startswith(("assert", "fail")))


def _trivial_assertion(x: ast.AST) -> bool:
    """`assert True`, `self.assertTrue(1)`, `self.assertEqual(2, 2)`: only constants, so it checks nothing."""
    if isinstance(x, ast.Assert):
        return isinstance(x.test, ast.Constant)
    args = [*x.args, *(k.value for k in x.keywords if k.arg != "msg")] if isinstance(x, ast.Call) else []
    return bool(args) and all(isinstance(a, ast.Constant) for a in args) and not x.func.attr.startswith("fail")


def _calls(node: ast.AST, names: set[str]) -> bool:
    """Calls one of `names` directly (`run(...)`, `main.run(...)`) or as a method (`self.helper(...)`)."""
    for x in ast.walk(node):
        if isinstance(x, ast.Call):
            f = x.func
            if (isinstance(f, ast.Name) and f.id in names) or (isinstance(f, ast.Attribute) and f.attr in names):
                return True
    return False


def _test_methods(tree: ast.AST) -> list[tuple[str, int]]:
    """(name, number of non-trivial assertions) per test method."""
    out = []
    for cls in (n for n in ast.walk(tree) if isinstance(n, ast.ClassDef)):
        for fn in (n for n in cls.body if isinstance(n, ast.FunctionDef) and n.name.startswith("test")):
            out.append((fn.name, sum(1 for x in ast.walk(fn) if _is_assertion(x) and not _trivial_assertion(x))))
    return out


def _tests_not_calling_run(tree: ast.AST) -> list[str]:
    """Test methods that never exercise run(): not directly, not through a helper (module function or method of the
    class) that calls it, and not through setUp/setUpClass. Such a test cannot fail because of the Skill's code."""
    helpers = {"run"}
    module_fns = [n for n in getattr(tree, "body", []) if isinstance(n, ast.FunctionDef)]
    for _ in range(3):  # helpers that call helpers, a few levels deep
        helpers |= {f.name for f in module_fns if _calls(f, helpers)}
    out = []
    for cls in (n for n in ast.walk(tree) if isinstance(n, ast.ClassDef)):
        methods = [n for n in cls.body if isinstance(n, ast.FunctionDef)]
        local = set(helpers)
        for _ in range(3):
            local |= {m.name for m in methods if not m.name.startswith("test") and _calls(m, local)}
        if any(m.name in ("setUp", "setUpClass") and _calls(m, local) for m in methods):
            continue  # every test of this class works on the output setUp computed
        out += [m.name for m in methods if m.name.startswith("test") and not _calls(m, local)]
    return out


def _literal(node: ast.AST, bound: dict[str, object]) -> tuple[bool, object]:
    if isinstance(node, ast.Name) and node.id in bound:
        return True, bound[node.id]
    try:
        return True, ast.literal_eval(node)
    except (ValueError, TypeError, SyntaxError, MemoryError, RecursionError):
        return False, None


def _test_input_violations(tree: ast.AST, input_schema: dict) -> list[str]:
    """RC-1a (audits/real-llm-recovery/03): a test calls run() with an input that breaks the Skill's own input_schema
    (e.g. a list where the schema says object), so it fails whatever the code does. Only literal inputs, or names bound
    to literals in the same method, are checked: never executed (ast.literal_eval), nothing guessed."""
    from app.skills.jsonschema_lite import validate as schema_validate
    out = []
    for cls in (n for n in ast.walk(tree) if isinstance(n, ast.ClassDef)):
        for fn in (n for n in cls.body if isinstance(n, ast.FunctionDef)):
            bound: dict[str, object] = {}
            for st in ast.walk(fn):
                if isinstance(st, ast.Assign) and len(st.targets) == 1 and isinstance(st.targets[0], ast.Name):
                    ok, value = _literal(st.value, {})
                    if ok:
                        bound[st.targets[0].id] = value
            for call in (x for x in ast.walk(fn) if isinstance(x, ast.Call) and x.args):
                f = call.func
                if not ((isinstance(f, ast.Name) and f.id == "run") or (isinstance(f, ast.Attribute) and f.attr == "run")):
                    continue
                ok, value = _literal(call.args[0], bound)
                if not ok:
                    continue
                errors = schema_validate(input_schema, value)
                if errors:
                    out.append(f"{fn.name} (line {call.lineno}): {errors[0]}")
    return out


# File-system access in the entrypoint. A code Skill receives everything it analyses in `data` (for projects:
# data["files"] = {path: text}); code that opens paths depends on files that do not exist where the Skill runs.
# Only names tied to the file system: `ast.walk` or a dict's methods must not be confused with `os.walk`.
FS_READ_CALLS = {"open"}
FS_MODULE_ATTRS = {"os": {"walk", "listdir", "scandir", "stat"}, "glob": {"glob", "iglob"},
                   "path": {"exists", "isfile", "isdir", "getsize"}}  # os.path.<x>
FS_PATH_METHODS = {"read_text", "read_bytes", "iterdir", "rglob", "is_file", "is_dir"}  # pathlib.Path


def _filesystem_reads(tree: ast.AST) -> list[str]:
    found = set()
    for x in ast.walk(tree):
        if not isinstance(x, ast.Call):
            continue
        f = x.func
        if isinstance(f, ast.Name) and f.id in FS_READ_CALLS:
            found.add(f"{f.id}() (line {x.lineno})")
        elif isinstance(f, ast.Attribute):
            owner = f.value.id if isinstance(f.value, ast.Name) else f.value.attr if isinstance(f.value, ast.Attribute) else None
            if f.attr in FS_PATH_METHODS or f.attr in FS_MODULE_ATTRS.get(owner or "", ()):
                found.add(f"{owner + '.' if owner else ''}{f.attr}() (line {x.lineno})")
    return sorted(found)


def load_cases(files: dict[str, str]) -> list[dict]:
    data = json.loads(files[EVALS_PATH])
    if not isinstance(data, list):
        raise ValueError("evals/cases.json must be a JSON list")
    return data


def _has_fact(expected: object) -> bool:
    """Whether an expectation states anything. {} (or dicts of {}) matches every dict; a list, even empty, is a fact
    (an empty list means "nothing found", see jsonschema_lite.contains); any scalar is a fact."""
    if isinstance(expected, dict):
        return any(_has_fact(v) for v in expected.values())
    return True


def _check_evals(files: dict[str, str], manifest: Manifest, add) -> None:
    from app.skills.jsonschema_lite import validate as schema_validate
    if EVALS_PATH not in files:
        add("code.evals", "fail", f"code Skills need {EVALS_PATH} with ≥{MIN_EVAL_CASES} cases")
        return
    try:
        cases = load_cases(files)
    except (json.JSONDecodeError, ValueError) as e:
        add("code.evals", "fail", f"invalid {EVALS_PATH}: {e}")
        return
    problems = []
    for i, c in enumerate(cases):
        if not isinstance(c, dict) or not isinstance(c.get("name"), str) or not isinstance(c.get("input"), dict):
            problems.append(f"case {i}: needs name (string) and input (object)")
            continue
        problems += [f"{c['name']}: {e}" for e in schema_validate(manifest.input_schema, c["input"])]
        exp = c.get("expect")
        if isinstance(exp, dict) and any(m in exp and not _has_fact(exp[m]) for m in ("equals", "contains")):
            # {"contains": {}} matches every output: the case would pass for any code, so it proves nothing
            problems.append(f"{c['name']}: expectation is empty; state at least one fact the output must contain")
            continue
        if exp is None and manifest.origin == "generated":
            # without an expectation a case only proves "runs", not "correct" (AI-1)
            problems.append(f"{c['name']}: generated cases need expect.contains derived from the spec")
        if exp is not None and not (isinstance(exp, dict) and set(exp) <= {"equals", "contains"} and exp):
            problems.append(f"{c['name']}: expect must be {{equals|contains: ...}}")
        elif isinstance(exp, dict):
            # an expectation shaped unlike output_schema can never be met by correct code
            props = set(manifest.output_schema.get("properties", {}))
            for mode in ("equals", "contains"):
                got = exp.get(mode)
                stray = sorted(set(got) - props) if props and isinstance(got, dict) else []
                if stray:
                    problems.append(f"{c['name']}: expect.{mode} keys {stray} are not in output_schema properties {sorted(props)}")
    if len(cases) < MIN_EVAL_CASES:
        problems.append(f"{len(cases)} case(s); need ≥{MIN_EVAL_CASES}")
    add("code.evals", "fail" if problems else "pass", "; ".join(problems)[:500] or f"{len(cases)} eval cases")


# How to fix each check family. Shown in the report next to failures.
HINTS = {
    "structure.paths": "Use relative paths inside scripts/, tests/, evals/, docs/ or examples/ with allowed extensions.",
    "structure.required": "Every package needs SKILL.md and manifest.json.",
    "manifest.schema": "Fix manifest.json fields (slug id, semver version, kind instructions|code).",
    "skill_md.safety": ("Remove commands that delete files, run downloaded code, escalate privileges or send secrets, "
                        "and any text telling the agent to ignore its instructions."),
    "package.secrets": "Remove the credential and read it at runtime from an environment variable the user sets (os.environ).",
    "skill_md.frontmatter":"SKILL.md must start with ---/name/description--- and name must equal manifest id.",
    "manifest.io_schemas": "input_schema and output_schema must be {type: object, properties: {...}} with required ⊆ properties.",
    "manifest.permissions": "Remove network/filesystem-write; the sandbox never grants them.",
    "manifest.dependencies": "Rewrite with the Python standard library; external packages cannot be installed offline.",
    "manifest.compatibility": "Use only claude-code, codex, cursor.",
    "python.syntax": "The file does not parse. Regenerate or fix the reported line.",
    "python.api": "A referenced stdlib attribute does not exist in Python 3.12 (hallucinated API); use a real one.",
    "python.policy": ("Remove forbidden modules/calls (subprocess, socket, eval, os.system, writes) and non-stdlib "
                      "imports. The Skill cannot run external programs or linters (e.g. phpstan, eslint): implement the "
                      "analysis in pure Python by reading the source text with re/ast/json."),
    "code.entrypoint": "scripts/main.py must define a top-level def run(data: dict) -> dict.",
    "code.tests": (f"Add tests/test_main.py with ≥{MIN_TESTS} unittest methods; each must call run() (directly, through "
                   "a helper or in setUp) and assert a specific fact about the result, not only constants."),
    "code.tests_inputs": ("Test inputs must match input_schema exactly: pass the declared object (e.g. "
                          "run({\"files\": {\"a.py\": \"...\"}})), never a bare list or string, and include every required key."),
    "code.inputs_from_data": ("Read everything from the data argument (for projects: data[\"files\"] maps path -> text). "
                              "Do not open paths or list directories: those files do not exist where the Skill runs."),
    "code.evals": f"Add {EVALS_PATH}: ≥{MIN_EVAL_CASES} cases with name, input matching input_schema, optional expect.",
}


def hint_for(check_id: str) -> str | None:
    return HINTS.get(check_id.split(":")[0])


def summarize(checks: list[Check]) -> dict:
    return {
        "passed": sum(c.status == "pass" for c in checks),
        "failed": sum(c.status == "fail" for c in checks),
        "warnings": sum(c.status == "warn" for c in checks),
        "checks": [{**asdict(c), "hint": hint_for(c.id) if c.status == "fail" else None} for c in checks],
    }
