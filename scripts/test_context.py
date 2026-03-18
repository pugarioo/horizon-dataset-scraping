import tree_sitter_java as tsjava
from tree_sitter import Language, Parser, Query

try:
    from tree_sitter import QueryCursor

    HAS_CURSOR = True
except ImportError:
    HAS_CURSOR = False

JAVA_LANGUAGE = Language(tsjava.language())
parser = Parser(JAVA_LANGUAGE)


class InferredContextEngine:
    def __init__(self):
        self.signatures = {}

    def extract_symbols(self, code_snippet):
        tree = parser.parse(bytes(code_snippet, "utf8"))
        root_node = tree.root_node

        query = Query(
            JAVA_LANGUAGE,
            """
            (local_variable_declaration
                type: (type_identifier) @type
                declarator: (variable_declarator
                    name: (identifier) @var_name))

            (method_invocation
                object: (identifier)? @object_name
                name: (identifier) @method_name
                arguments: (argument_list) @args)

            (assignment_expression
                left: (identifier) @assigned_var)
            """,
        )

        if HAS_CURSOR:
            cursor = QueryCursor(query)
            matches = cursor.matches(root_node)
        else:
            matches = query.matches(root_node)

        var_to_type = {}
        context_map = {}
        unresolved_fields = set()

        for match in matches:
            captures_dict = match[1] if isinstance(match, tuple) else match

            def get_text(tag):
                if tag in captures_dict:
                    nodes = captures_dict[tag]
                    node = nodes[0] if isinstance(nodes, list) else nodes
                    return node.text.decode("utf8")
                return None

            def get_node(tag):
                if tag in captures_dict:
                    nodes = captures_dict[tag]
                    return nodes[0] if isinstance(nodes, list) else nodes
                return None

            # Map local variables
            t_name = get_text("type")
            v_name = get_text("var_name")
            if t_name and v_name:
                var_to_type[v_name] = t_name

            # Map method dependencies
            obj_name = get_text("object_name")
            meth_name = get_text("method_name")
            args_node = get_node("args")

            if obj_name and meth_name:
                class_name = var_to_type.get(
                    obj_name, obj_name[0].upper() + obj_name[1:]
                )
                arg_count = 0
                if args_node and args_node.child_count > 2:
                    arg_count = (args_node.child_count - 1) // 2

                if class_name not in context_map:
                    context_map[class_name] = {}

                if meth_name not in context_map[class_name]:
                    context_map[class_name][meth_name] = arg_count
                else:
                    context_map[class_name][meth_name] = max(
                        context_map[class_name][meth_name], arg_count
                    )

            # Map unresolved assignments
            assigned_var = get_text("assigned_var")
            if assigned_var and assigned_var not in var_to_type:
                unresolved_fields.add(assigned_var)

        return self.generate_stubs(context_map, unresolved_fields)

    def generate_stubs(self, context_map, unresolved_fields):
        stubs = []

        # 1. Generate Virtual Classpath for external objects
        for class_name, methods in context_map.items():
            stub = f"public class {class_name} {{\n"
            for m_name, arg_count in methods.items():
                params = ", ".join([f"Object arg{i}" for i in range(arg_count)])
                stub += f"    public Object {m_name}({params}) {{ return null; }}\n"
            stub += "}"
            stubs.append(stub)

        # 2. Generate Wrapper Context for missing local fields
        if unresolved_fields:
            wrapper = "public class SnippetContext {\n"
            for field in unresolved_fields:
                wrapper += f"    public Object {field};\n"
            wrapper += "    // Inject user snippet here\n}"
            stubs.append(wrapper)

        if not stubs:
            return "// No external symbols inferred."

        return "\n".join(stubs)


# --- TEST EXECUTION ---
if __name__ == "__main__":
    engine = InferredContextEngine()

    test_snippet = """
    public void split(final String label) {
        if (runningState != State.RUNNING) {
            throw new IllegalStateException("Stopwatch is not running.");
        }
        stopTimeNanos = System.nanoTime();
        stopInstant = Instant.now();
        splitState = SplitState.SPLIT;
        splits.add(new Split(label, Duration.ofNanos(stopTimeNanos - startTimeNanos)));
    }
    """

    print("### ORIGINAL SNIPPET ###")
    print(test_snippet)
    print("\n### GENERATED INFERRED CONTEXT ###")
    print(engine.extract_symbols(test_snippet))
