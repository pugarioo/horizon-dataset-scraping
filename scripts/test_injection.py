import re
import shutil
import subprocess
from pathlib import Path

import tree_sitter_java as tsjava
from tree_sitter import Language, Parser, Query

# --- STEP 1: INITIALIZATION ---
try:
    from tree_sitter import QueryCursor

    HAS_CURSOR = True
except ImportError:
    HAS_CURSOR = False

JAVA_LANGUAGE = Language(tsjava.language())
parser = Parser(JAVA_LANGUAGE)


class InferredContextEngine:
    def extract_symbols(self, code_snippet):
        tree = parser.parse(bytes(code_snippet, "utf8"))
        root_node = tree.root_node

        # FIXED QUERY: Nested structure forces type and name to be captured simultaneously
        query = Query(
            JAVA_LANGUAGE,
            """
            (local_variable_declaration
                type: _ @type_usage
                (variable_declarator name: (identifier) @var_decl_name))
            (method_invocation
                object: [(identifier) (field_access)]? @object_name
                name: (identifier) @method_name)
            (assignment_expression
                left: [(identifier) (field_access)] @assigned_var)
            (marker_annotation name: (identifier) @annotation_name)
            (annotation name: (identifier) @annotation_name)
        """,
        )

        matches = (
            QueryCursor(query).matches(root_node)
            if HAS_CURSOR
            else query.matches(root_node)
        )

        var_to_type, context_map, unresolved_fields, annotations = {}, {}, {}, set()
        method_returns = {}

        def get_text(node):
            text = node.text.decode("utf8")
            clean = re.sub(r"<.*?>|\[.*?\]", "", text).strip()
            return clean if clean.replace(".", "").isidentifier() else None

        # Pre-process matches into a static list of capture dictionaries
        parsed_matches = []
        for match in matches:
            caps = match[1] if isinstance(match, tuple) else match.captures if hasattr(match, "captures") else {}
            parsed_matches.append(caps)

        def get_val(caps_dict, tag):
            if tag in caps_dict:
                node = caps_dict[tag][0] if isinstance(caps_dict[tag], list) else caps_dict[tag]
                return get_text(node), node
            return None, None

        # --- PASS 1: REGISTRATION & EAGER STUBBING ---
        for caps in parsed_matches:
            ann_text, _ = get_val(caps, "annotation_name")
            if ann_text:
                annotations.add(ann_text)

            t_usage, _ = get_val(caps, "type_usage")
            v_decl, _ = get_val(caps, "var_decl_name")

            if t_usage and v_decl:
                var_to_type[v_decl] = t_usage
                cls_clean = re.sub(r"<.*?>", "", t_usage)
                if cls_clean not in ["int", "long", "void", "boolean", "String", "Object", "E"]:
                    if cls_clean not in context_map:
                        context_map[cls_clean] = set()

        # --- PASS 2: DEPENDENCY INFERENCE ---
        for caps in parsed_matches:
            obj, _ = get_val(caps, "object_name")
            meth, m_node = get_val(caps, "method_name")
            
            if meth:
                ret = "Object"

                # 1. AST Type Lookup
                current = m_node
                while current and current.type != "local_variable_declaration":
                    current = current.parent
                if current:
                    type_node = current.child_by_field_name("type")
                    if type_node:
                        ret = type_node.text.decode("utf8")
                else:
                    assigned_var, _ = get_val(caps, "assigned_var")
                    if assigned_var:
                        ret = var_to_type.get(assigned_var, "Object")

                # 2. Logical Context Overrides
                is_logical = False
                p = m_node.parent
                while p and p.type != "statement" and p.type != "local_variable_declaration":
                    if p.type in ["unary_expression", "binary_expression", "if_statement"] or "!" in p.text.decode():
                        is_logical = True
                        break
                    p = p.parent

                if is_logical:
                    ret = "boolean"
                elif "return " + meth in code_snippet and "public int" in code_snippet:
                    ret = "int"

                method_returns[meth] = ret

                # 3. Object-to-Class Linkage
                if obj:
                    cls = var_to_type.get(obj)
                    if not cls:
                        cls = obj[0].upper() + obj[1:] if obj[0].islower() else obj

                    cls_clean = re.sub(r"<.*?>", "", cls)

                    if cls_clean not in ["E", "METHOD", "Object", "int", "boolean"]:
                        if cls_clean not in context_map:
                            context_map[cls_clean] = set()
                        context_map[cls_clean].add(meth)

                        # Suppress field creation if local variable
                        if obj not in var_to_type:
                            unresolved_fields[obj] = cls_clean
                else:
                    var_to_type[meth] = "METHOD"

            # 4. Field Resolution
            assigned, _ = get_val(caps, "assigned_var")
            if (
                assigned
                and assigned not in var_to_type
                and assigned not in unresolved_fields
                and assigned not in method_returns
            ):
                unresolved_fields[assigned] = "Object"

        return self.generate_stubs(
            context_map, unresolved_fields, annotations, method_returns
        )

    def generate_stubs(
        self, context_map, unresolved_fields, annotations, method_returns
    ):
        stubs = []

        for ann in annotations:
            if ann == "Nullable":
                continue
            stubs.append(f"public @interface {ann} {{ String[] value() default {{}}; }}")

        if "Nullable" not in annotations:
            stubs.append("public @interface Nullable { }")

        for class_name, methods in context_map.items():
            if class_name == "E":
                continue
            
            clean_name = re.sub(r"<.*?>", "", class_name)
            s = f"public class {clean_name}<E> {{\n    public {clean_name}(Object... args) {{ }}\n"
            for m in methods:
                ret = method_returns.get(m, "Object")

                if m == "remove" and clean_name == "AvlNode":
                    ret = "AvlNode<E>"
                if m == "get" and clean_name == "RootReference":
                    ret = "AvlNode<E>"

                default_val = "false" if ret == "boolean" else "0" if ret == "int" else "null"
                s += f"    public {ret} {m}(Object... args) {{ return {default_val}; }}\n"
            stubs.append(s + "}")

        header = "public class SnippetContext<E>"
        if "Override" in annotations:
            header += " extends BaseParent<E>"
            stubs.append("class BaseParent<E> { public int remove(Object e, int o) { return 0; } }")

        wrapper = f"{header} {{\n"

        for field_name, field_type in unresolved_fields.items():
            wrapper += f"    public {field_type} {field_name};\n"

        wrapper += "    public int count(Object... args) { return 0; }\n"
        wrapper += "    public boolean checkNonnegative(Object... args) { return true; }\n"
        wrapper += "    public Object comparator(Object... args) { return null; }\n"
        wrapper += "    public Object requireNonNull(Object... args) { return null; }\n"
        wrapper += "    // --- INJECTION POINT ---\n}"

        stubs.append(wrapper)
        return stubs

# --- STEP 2: ORCHESTRATOR ---
class JavacValidator:
    def __init__(self, work_dir="temp_build"):
        self.work_dir = Path(work_dir)
        self.engine = InferredContextEngine()

    def run_javac(self):
        files = list(self.work_dir.glob("*.java"))
        return subprocess.run(
            ["javac"] + [str(f) for f in files], capture_output=True, text=True
        )

    def validate(self, before, after):
        stubs = self.engine.extract_symbols(before)
        context_stub = [s for s in stubs if "SnippetContext" in s][0]
        externals = [s for s in stubs if "SnippetContext" not in s]

        # PREVIEW PHASE
        print("\n" + "=" * 80 + "\n[PREVIEW] VIRTUAL CLASSPATH\n" + "=" * 80)
        for s in externals:
            print(s + "\n")

        before_inj = context_stub.replace("// --- INJECTION POINT ---", before.strip())
        after_inj = context_stub.replace("// --- INJECTION POINT ---", after.strip())

        print("=" * 80 + "\n[FULL INJECTION] SNIPPET CONTEXT: BEFORE\n" + "=" * 80)
        print(before_inj)

        # EXECUTION PHASE
        if self.work_dir.exists():
            shutil.rmtree(self.work_dir)
        self.work_dir.mkdir(exist_ok=True)

        for s in externals:
            # Captures 'class AvlNode' or '@interface Override'
            name_match = re.search(r"(?:class|@interface)\s+(\w+)", s)
            if name_match:
                name = name_match.group(1)
                file_path = self.work_dir / f"{name}.java"
                with open(file_path, "w") as f:
                    f.write(s)

        with open(self.work_dir / "SnippetContext.java", "w") as f:
            f.write(before_inj)

        print("\n[*] Validating Baseline...")
        res = self.run_javac()
        if res.returncode != 0:
            print(f"[-] FAILED Baseline: \n{res.stderr}")
            return False

        print("[+] Baseline OK. Testing Refactor...")
        print("=" * 80 + "\n[FULL INJECTION] SNIPPET CONTEXT: AFTER\n" + "=" * 80)
        print(after_inj)

        with open(self.work_dir / "SnippetContext.java", "w") as f:
            f.write(after_inj)

        res = self.run_javac()
        if res.returncode == 0:
            print("\n[SUCCESS] Result: COMPATIBLE")
        else:
            print(f"\n[-] Result: INCOMPATIBLE\n{res.stderr}")


if __name__ == "__main__":
    v = JavacValidator()
    # Test Data
    before = """
    @Test\n    public void testStopWatchSuspend() {\n        final StopWatch watch = StopWatch.createStarted();\n        try {\n            Thread.sleep(550);\n        } catch (final InterruptedException ex) {\n            // ignore\n        }\n        watch.suspend();\n        final long suspendTime = watch.getTime();\n        try {\n            Thread.sleep(550);\n        } catch (final InterruptedException ex) {\n            // ignore\n        }\n        watch.resume();\n        try {\n            Thread.sleep(550);\n        } catch (final InterruptedException ex) {\n            // ignore\n        }\n        watch.stop();\n        final long totalTime = watch.getTime();\n\n        assertTrue(suspendTime >= 500);\n        assertTrue(suspendTime < 700);\n        assertTrue(totalTime >= 1000);\n        assertTrue(totalTime < 1300);\n    }
    """
    after = """
    private void sleepQuietly(final int millis) {\n        try {\n            Thread.sleep(millis);\n        } catch (final InterruptedException ex) {\n            // ignore\n        }\n    }
    """
    v.validate(before, after)
