#!/usr/bin/env python3
"""
ast_patcher.py — AST-Based Java Snippet Patcher
================================================
Replaces the regex-based jcoffee_runner.py approach with a structured,
AST-driven repair loop backed by javac compilation feedback.

Usage:
    python3 ast_patcher.py '<java snippet>'
    python3 ast_patcher.py - < snippet.java

Returns the final compilable Java source on stdout, or exits non-zero
printing the final javac stderr if the snippet cannot be repaired.
"""

import re
import os
import sys
import subprocess
import tempfile
import textwrap

try:
    import javalang
except ImportError:
    sys.exit("javalang is required: pip install javalang")

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

MAX_ITERATIONS = 15
WRAPPER_CLASS  = "ASTWrapper"
WRAPPER_METHOD = "context"

# FlexProxy is an inner stub class whose instances absorb arbitrary method
# calls (via generics overloads) so that variables typed as FlexProxy can have
# any method invoked on them without further errors.
_FLEX_PROXY = """\
    /** Stub class: absorbs arbitrary method calls on unknown-typed variables. */
    @SuppressWarnings({"unchecked","unused"})
    static class FlexProxy {
        public FlexProxy() {}
        public FlexProxy(Object... args) {}
        public <T> T add(Object... args) { return null; }
        public <T> T get(Object... args) { return null; }
        public <T> T put(Object... args) { return null; }
        public <T> T remove(Object... args) { return null; }
        public <T> T set(Object... args) { return null; }
        public <T> T invoke(Object... args) { return null; }
        public int size() { return 0; }
        public boolean isEmpty() { return false; }
        public boolean contains(Object o) { return false; }
        public <T> T __generic__(Object... args) { return null; }
    }"""

STANDARD_IMPORTS = textwrap.dedent("""\
    import java.io.*;
    import java.lang.*;
    import java.util.*;
    import java.math.*;
    import java.net.*;
    import java.security.*;
    import java.time.*;
    import java.time.temporal.*;
""")

# Arithmetic binary operators that require numeric operands
_ARITHMETIC_OPS = {"-", "+", "*", "/", "%", "&", "|", "^", "<<", ">>", ">>>"}

# Default initializers for primitive types
_PRIMITIVE_INIT: dict[str, str] = {
    "long":    "0L",
    "int":     "0",
    "short":   "(short)0",
    "byte":    "(byte)0",
    "char":    "'\\0'",
    "double":  "0.0",
    "float":   "0.0f",
    "boolean": "false",
}

def _field_init(type_str: str) -> str:
    """Return a valid Java initializer expression for *type_str*."""
    return _PRIMITIVE_INIT.get(type_str, f"new {type_str}()")

# Matches: identifier.methodName( — the identifier is a method receiver
_RE_RECEIVER = re.compile(r'\b([A-Za-z_][\w$]*)\s*\.\s*[A-Za-z_][\w$]*\s*\(')

def _detect_receivers(snippet: str) -> set[str]:
    """
    Statically analyse *snippet* to detect identifiers that are used as
    method receivers (i.e. appear as `obj.method(`).  These variables must
    NOT be re-typed to primitive types during arithmetic error resolution.
    """
    receivers: set[str] = set()
    for m in _RE_RECEIVER.finditer(snippet):
        receivers.add(m.group(1))
    return receivers

# ---------------------------------------------------------------------------
# JavaSourceModel — manages source as logical sections
# ---------------------------------------------------------------------------

class JavaSourceModel:
    """
    Represents a Java compilation unit as distinct sections that serialize
    into a brace-balanced, scoping-correct .java file.

    Sections (when is_wrapped=True):
        [imports]
        public class ASTWrapper {
            FlexProxy (inner class)
            [injected_fields]     ← typed variable stubs (class level)
            [injected_methods]    ← method stubs (class level)
            public void context() throws Throwable {
                <user code>
            }
        }
        [class_stubs]             ← top-level class stubs

    All mutations append to lists; the original user code is never modified.
    """

    def __init__(self, user_code: str, is_wrapped: bool):
        self.is_wrapped   = is_wrapped
        self.user_code    = user_code

        # Ordered lists so serialization is deterministic
        self.injected_fields:  list[str] = []
        self.injected_methods: list[str] = []
        self.class_stubs:      list[str] = []

        # Maps variable name → current type string (so we can upgrade types)
        self._field_types:    dict[str, str] = {}
        # Already-seen method names
        self._seen_methods:   set[str] = set()
        # Already-seen class names
        self._seen_classes:   set[str] = set()
        # Variables used as method receivers — must NOT be re-typed to primitives
        self._receiver_vars:  set[str] = set()

    # ------------------------------------------------------------------ stubs

    def add_class_stub(self, name: str) -> bool:
        """Append a top-level class stub. Returns True if newly added."""
        if name in self._seen_classes:
            return False
        self._seen_classes.add(name)
        self.class_stubs.append(
            f"@SuppressWarnings({{\"unchecked\",\"unused\"}})\n"
            f"class {name} {{\n"
            f"    public {name}() {{}}\n"
            f"    public {name}(Object... args) {{}}\n"
            f"    // Allow calling arbitrary methods on this stub\n"
            f"    public <T> T __stub__(Object... args) {{ return null; }}\n"
            f"}}"
        )
        return True

    def add_method_stub(self, name: str) -> bool:
        """Inject a generic method stub inside ASTWrapper. Returns True if newly added."""
        if name in self._seen_methods:
            return False
        self._seen_methods.add(name)
        self.injected_methods.append(
            f"    @SuppressWarnings({{\"unchecked\",\"unused\"}})\n"
            f"    public static <T> T {name}(Object... args) {{ return null; }}"
        )
        return True

    def add_field_stub(self, name: str, type_str: str = "FlexProxy") -> bool:
        """
        Inject a typed field stub inside ASTWrapper.

        If *name* already exists with a different type, upgrades the type.
        Returns True if something changed.
        """
        old_type = self._field_types.get(name)
        if old_type == type_str:
            return False  # already correct

        self._field_types[name] = type_str
        # Rebuild injected_fields from the type map each time to avoid dupes
        self.injected_fields = [
            f"    public static {t} {n} = {_field_init(t)};"
            for n, t in self._field_types.items()
        ]
        return True

    def upgrade_field_to_long(self, name: str) -> bool:
        """Re-type an existing field stub to `long` for arithmetic support.
        Skips variables that are known method receivers (they need FlexProxy)."""
        if name in self._receiver_vars:
            return False  # protect receiver variables from primitive re-typing
        current = self._field_types.get(name, "FlexProxy")
        if current == "long":
            return False
        return self.add_field_stub(name, "long")

    # ---------------------------------------------------------------- serialise

    def serialize(self) -> str:
        """Deterministically emit a complete, brace-balanced .java source."""
        parts: list[str] = [STANDARD_IMPORTS]

        if self.is_wrapped:
            parts.append(f"public class {WRAPPER_CLASS} {{")
            # FlexProxy inner class always present
            parts.append(_FLEX_PROXY)

            if self.injected_fields:
                parts.append("\n    // --- INJECTED FIELDS ---")
                parts.extend(self.injected_fields)

            if self.injected_methods:
                parts.append("\n    // --- INJECTED METHODS ---")
                parts.extend(self.injected_methods)

            parts.append(f"\n    public void {WRAPPER_METHOD}() throws Throwable {{")
            for line in self.user_code.splitlines():
                parts.append("        " + line if line.strip() else "")
            parts.append("    }")   # close method
            parts.append("}")       # close ASTWrapper

        else:
            parts.append(self.user_code)

        if self.class_stubs:
            parts.append("\n// --- INJECTED CLASS STUBS ---")
            parts.extend(self.class_stubs)

        return "\n".join(parts)

# ---------------------------------------------------------------------------
# ErrorParser — extract symbol info from javac stderr
# ---------------------------------------------------------------------------

# `symbol:` patterns
_RE_CLASS    = re.compile(r"symbol\s*:\s+class\s+(\w+)")
_RE_METHOD   = re.compile(r"symbol\s*:\s+method\s+(\w+)\s*\(")
_RE_VARIABLE = re.compile(r"symbol\s*:\s+variable\s+(\w+)")

# `location:` pattern — captures what the method was called on
_RE_LOC_VAR  = re.compile(r"location\s*:\s+variable\s+(\w+)\s+of\s+type\s+(\w+)")
_RE_LOC_CLS  = re.compile(r"location\s*:\s+class\s+(\w+)")

# bad operand types for binary operator 'X'
_RE_BAD_OP   = re.compile(r"bad operand types for binary operator '([^']+)'")
_RE_FIRST_T  = re.compile(r"first type:\s+(\S+)")
_RE_SECOND_T = re.compile(r"second type:\s+(\S+)")


def parse_errors(stderr: str) -> list[dict]:
    """
    Parse javac stderr and return a list of structured error dicts.

    Each dict has at minimum:
        {'kind': str, ...}

    Possible shapes:
        {'kind': 'class',    'name': str}
        {'kind': 'method',   'name': str, 'location_var': str|None, 'location_cls': str|None}
        {'kind': 'variable', 'name': str}
        {'kind': 'bad_operand', 'op': str, 'first_type': str, 'second_type': str,
         'snippet': str}   ← the source line snippet from the caret block
    """
    # Split by individual error blocks (each starts with a file:line: error: header)
    # We work line-by-line and accumulate context
    results: list[dict] = []
    seen: set[str] = set()

    lines = stderr.splitlines()
    i = 0
    while i < len(lines):
        line = lines[i]

        # ── bad operand types ───────────────────────────────────────────────
        m_op = _RE_BAD_OP.search(line)
        if m_op:
            op = m_op.group(1)
            first_t = second_t = ""
            source_line = ""
            # Look ahead a few lines for type info and source context
            # javac format after the error header:
            #   <source line>
            #   <caret line (spaces + ^)>
            #   first type: ...
            #   second type: ...
            for k, jline in enumerate(lines[i:i+8]):
                mf = _RE_FIRST_T.search(jline)
                if mf:
                    first_t = mf.group(1)
                ms = _RE_SECOND_T.search(jline)
                if ms:
                    second_t = ms.group(1)
                # The source line is the first line that looks like code
                # (non-empty, not the header, not a type annotation line)
                if (k > 0 and not source_line
                        and jline.strip()
                        and not jline.strip().startswith(("first", "second", "^", "//"))
                        and ":" not in jline[:jline.find(" ") + 1 if " " in jline else 1]):
                    source_line = jline.strip()
            key = f"bad_operand:{op}"
            if key not in seen:
                seen.add(key)
                results.append({
                    "kind": "bad_operand",
                    "op": op,
                    "first_type": first_t,
                    "second_type": second_t,
                    "source_line": source_line,
                })
            i += 1
            continue

        # ── cannot find symbol ──────────────────────────────────────────────
        if "cannot find symbol" in line:
            # Gather the next few lines for symbol/location details
            block = "\n".join(lines[i:i+10])

            mc = _RE_CLASS.search(block)
            mm = _RE_METHOD.search(block)
            mv = _RE_VARIABLE.search(block)
            ml_var = _RE_LOC_VAR.search(block)
            ml_cls = _RE_LOC_CLS.search(block)

            if mc:
                name = mc.group(1)
                key = f"class:{name}"
                if key not in seen:
                    seen.add(key)
                    results.append({"kind": "class", "name": name})

            elif mm:
                name = mm.group(1)
                loc_var = ml_var.group(1) if ml_var else None
                loc_var_type = ml_var.group(2) if ml_var else None
                loc_cls = ml_cls.group(1) if ml_cls else None
                key = f"method:{name}:{loc_var}:{loc_cls}"
                if key not in seen:
                    seen.add(key)
                    results.append({
                        "kind": "method",
                        "name": name,
                        "location_var": loc_var,
                        "location_var_type": loc_var_type,
                        "location_cls": loc_cls,
                    })

            elif mv:
                name = mv.group(1)
                key = f"variable:{name}"
                if key not in seen:
                    seen.add(key)
                    results.append({"kind": "variable", "name": name})

        i += 1

    return results

# ---------------------------------------------------------------------------
# Fragment detection
# ---------------------------------------------------------------------------

def _has_top_level_class(snippet: str) -> bool:
    """Return True if snippet already contains a top-level class declaration."""
    if not re.search(r'\bclass\b', snippet):
        return False
    try:
        tree = javalang.parse.parse(snippet)
        return bool(tree.types)
    except javalang.parser.JavaSyntaxError:
        return True  # heuristic: has the keyword, assume it's a class
    except Exception:
        return False

# ---------------------------------------------------------------------------
# Compilation helper
# ---------------------------------------------------------------------------

def _compile(java_source: str, source_file: str) -> tuple[int, str]:
    """Write source to file and invoke javac; return (returncode, stderr)."""
    with open(source_file, "w", encoding="utf-8") as fh:
        fh.write(java_source)
    result = subprocess.run(
        ["javac", source_file, "-d", "/tmp/"],
        stderr=subprocess.PIPE,
        stdout=subprocess.PIPE,
    )
    return result.returncode, result.stderr.decode("utf-8", errors="replace")

# ---------------------------------------------------------------------------
# AST Transformer — applies parsed errors to the JavaSourceModel
# ---------------------------------------------------------------------------

def _apply_errors(model: JavaSourceModel, errors: list[dict]) -> bool:
    """
    Apply all errors to the model, injecting/upgrading stubs as needed.
    Returns True if any change was made (progress), False otherwise.
    """
    made_progress = False

    for err in errors:
        kind = err["kind"]

        if kind == "class":
            # Missing top-level class → add class stub at CompilationUnit level
            if model.add_class_stub(err["name"]):
                made_progress = True

        elif kind == "method":
            name = err["name"]
            loc_var = err.get("location_var")
            loc_var_type = err.get("location_var_type")

            if loc_var and loc_var_type in ("Object", "FlexProxy"):
                # Method called on a variable typed as Object/FlexProxy.
                # Mark this variable as a receiver so it won't be re-typed to long.
                model._receiver_vars.add(loc_var)
                if model.add_field_stub(loc_var, "FlexProxy"):
                    made_progress = True
            elif loc_var is None and err.get("location_cls") in (WRAPPER_CLASS, None):
                # Bare method call (no receiver) inside ASTWrapper context
                if model.add_method_stub(name):
                    made_progress = True
            else:
                # Method on an unknown class — add a method stub on ASTWrapper
                # as a fallback (won't fix it but avoids infinite loop)
                if model.add_method_stub(name):
                    made_progress = True

        elif kind == "variable":
            # Missing variable → inject as FlexProxy (supports method calls on it)
            name = err["name"]
            if model.add_field_stub(name, "FlexProxy"):
                made_progress = True

        elif kind == "bad_operand":
            # Arithmetic operator on Object types → upgrade operand vars to long.
            # Use the source_line from the error to find ONLY the variables
            # that actually appear on that line (avoids upgrading unrelated vars).
            op = err.get("op", "")
            if op in _ARITHMETIC_OPS:
                source_line = err.get("source_line", "")
                for var_name, var_type in list(model._field_types.items()):
                    if var_type in ("FlexProxy", "Object"):
                        # Only upgrade if the var appears on the erring line
                        # (or if we have no line context — upgrade all as fallback)
                        if not source_line or re.search(r'\b' + re.escape(var_name) + r'\b', source_line):
                            if model.upgrade_field_to_long(var_name):
                                made_progress = True

    return made_progress

# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def patch(snippet: str) -> tuple[str | None, str]:
    """
    Attempt to repair *snippet* into a compilable Java source file.

    Returns:
        (source, "")         — if javac exits 0 after ≤ MAX_ITERATIONS
        (None, final_stderr) — if the snippet could not be repaired
    """
    snippet = snippet.strip()

    # Phase 1 — Fragment detection & wrapping
    is_wrapped = not _has_top_level_class(snippet)
    model = JavaSourceModel(snippet, is_wrapped)

    # Pre-analysis: mark method receivers so they're never re-typed to primitives
    model._receiver_vars = _detect_receivers(snippet)

    class_name = WRAPPER_CLASS if is_wrapped else _extract_public_class(snippet)
    tmp_dir   = tempfile.mkdtemp(prefix="ast_patcher_")
    java_file = os.path.join(tmp_dir, f"{class_name}.java")

    try:
        last_stderr = ""
        for iteration in range(MAX_ITERATIONS):
            source = model.serialize()
            rc, stderr = _compile(source, java_file)

            if rc == 0:
                return source, ""

            last_stderr = stderr
            errors = parse_errors(stderr)

            if not errors:
                break   # unrecognised errors; give up

            made_progress = _apply_errors(model, errors)

            if not made_progress:
                break   # all symbols already injected but still failing

        return None, last_stderr

    finally:
        try:
            if os.path.exists(java_file):
                os.remove(java_file)
            os.rmdir(tmp_dir)
        except OSError:
            pass


def _extract_public_class(source: str) -> str:
    """Best-effort extraction of the public class name from a source string."""
    m = re.search(r'\bpublic\s+class\s+(\w+)', source)
    if m:
        return m.group(1)
    m = re.search(r'\bclass\s+(\w+)', source)
    if m:
        return m.group(1)
    return "Unknown"

# ---------------------------------------------------------------------------
# Doctests for ErrorParser
# ---------------------------------------------------------------------------

def _run_doctests():
    """
    >>> errs = parse_errors(
    ...     'ASTWrapper.java:3: error: cannot find symbol\\n'
    ...     '  symbol:   class Split\\n'
    ...     '  location: class ASTWrapper\\n')
    >>> errs[0]['kind'], errs[0]['name']
    ('class', 'Split')

    >>> errs = parse_errors(
    ...     'ASTWrapper.java:3: error: cannot find symbol\\n'
    ...     '  symbol:   method ofNanos(long)\\n'
    ...     '  location: class ASTWrapper\\n')
    >>> errs[0]['kind'], errs[0]['name']
    ('method', 'ofNanos')

    >>> errs = parse_errors(
    ...     'ASTWrapper.java:3: error: cannot find symbol\\n'
    ...     '  symbol:   variable label\\n'
    ...     '  location: class ASTWrapper\\n')
    >>> errs[0]['kind'], errs[0]['name']
    ('variable', 'label')

    >>> # deduplication
    >>> r = parse_errors(
    ...     'ASTWrapper.java:3: error: cannot find symbol\\nsymbol: class Foo\\n'
    ...     'ASTWrapper.java:5: error: cannot find symbol\\nsymbol: class Foo\\n')
    >>> len(r)
    1

    >>> # bad operand types
    >>> r = parse_errors(
    ...     'ASTWrapper.java:5: error: bad operand types for binary operator \\'-\\'\\n'
    ...     '  first type:  Object\\n'
    ...     '  second type: Object\\n')
    >>> r[0]['kind'], r[0]['op']
    ('bad_operand', '-')
    """
    import doctest, sys
    # Import self
    import importlib.util
    spec = importlib.util.spec_from_file_location("ast_patcher", __file__)
    mod  = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    results = doctest.testmod(mod, verbose=False)
    if results.failed:
        print(f"[DOCTEST] {results.failed} failure(s) in {results.attempted} tests")
    else:
        print(f"[DOCTEST] All {results.attempted} tests passed.")

# ---------------------------------------------------------------------------
# CLI entry point
# ---------------------------------------------------------------------------

def main():
    import argparse

    ap = argparse.ArgumentParser(
        prog="ast_patcher.py",
        description=textwrap.dedent("""\
            AST-Based Java Snippet Patcher
            ─────────────────────────────
            Wraps a raw Java snippet in a synthetic class, then iteratively
            resolves javac errors by injecting stubs (classes, methods, fields)
            around the original code.  The INPUT SNIPPET IS NEVER MODIFIED —
            it is placed verbatim inside the wrapper's context() method.
        """),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    ap.add_argument("-i", "--input",   metavar="FILE",
                    help="read the Java snippet from FILE (default: stdin)")
    ap.add_argument("-o", "--output",  metavar="FILE",
                    help="write the patched source to FILE (default: stdout)")
    ap.add_argument("-s", "--snippet", metavar="CODE",
                    help="inline Java snippet string (alternative to --input)")
    ap.add_argument("--test", action="store_true",
                    help="run built-in doctests and exit")
    # Positional fallback: ast_patcher.py '<snippet>'
    ap.add_argument("inline", nargs="*",
                    help=argparse.SUPPRESS)

    args = ap.parse_args()

    if args.test:
        _run_doctests()
        return

    # ── Resolve the input snippet ──────────────────────────────────────────
    if args.snippet:
        snippet = args.snippet
    elif args.input:
        try:
            with open(args.input, "r", encoding="utf-8") as fh:
                snippet = fh.read()
        except OSError as exc:
            ap.error(f"Cannot read input file: {exc}")
    elif args.inline:
        snippet = " ".join(args.inline)
    else:
        # Fall back to stdin
        if sys.stdin.isatty():
            ap.print_help()
            sys.exit(0)
        snippet = sys.stdin.read()

    # ── Patch ─────────────────────────────────────────────────────────────
    result, stderr = patch(snippet)

    if result is None:
        print(f"[ast_patcher] Could not repair snippet after {MAX_ITERATIONS} iterations.",
              file=sys.stderr)
        print("[ast_patcher] Final javac output:", file=sys.stderr)
        print(stderr, file=sys.stderr)
        sys.exit(1)

    # ── Write output ───────────────────────────────────────────────────────
    if args.output:
        try:
            os.makedirs(os.path.dirname(os.path.abspath(args.output)), exist_ok=True)
            with open(args.output, "w", encoding="utf-8") as fh:
                fh.write(result)
            print(f"[ast_patcher] Patched source written to: {args.output}", file=sys.stderr)
        except OSError as exc:
            ap.error(f"Cannot write output file: {exc}")
    else:
        print(result)


if __name__ == "__main__":
    main()

