import sys
from pathlib import Path

import javalang


class JavaSnippetValidator:
    """
    Syntactic validator for Java code fragments.
    Uses a multi-tier AST parsing strategy to identify valid structures
    without requiring a full classpath or compiler feedback loop.
    """

    def __init__(self):
        # Tiers represent the structural levels of Java code
        self.templates = [
            lambda s: s,  # Tier 0: Full Compilation Unit (Class/Interface)
            lambda s: (
                f"class ASTWrapper {{\n{s}\n}}"
            ),  # Tier 1: Class Body (Methods/Fields)
            lambda s: (
                f"class ASTWrapper {{\nvoid m() {{\n{s}\n}}\n}}"
            ),  # Tier 2: Block/Statement
        ]

    def validate(self, snippet):
        """
        Attempts to parse the snippet across three structural tiers.
        Returns (is_valid, tier_index).
        """
        clean_snippet = snippet.strip()

        for index, template in enumerate(self.templates):
            try:
                wrapped_code = template(clean_snippet)
                javalang.parse.parse(wrapped_code)
                return True, index
            except (
                javalang.parser.JavaSyntaxError,
                javalang.tokenizer.LexerError,
                TypeError,
                IndexError,
            ):
                continue

        return False, -1


def run_validator(input_text):
    validator = JavaSnippetValidator()
    is_valid, tier = validator.validate(input_text)

    tier_map = {
        0: "Compilation Unit (Full Class)",
        1: "Class Members (Method/Field)",
        2: "Statements/Block",
    }

    print("-" * 40)
    print(f"Validation Result: {'[SUCCESS]' if is_valid else '[FAILURE]'}")
    if is_valid:
        print(f"Structure Type: {tier_map[tier]}")
    else:
        print("Error: Snippet is syntactically invalid or truncated.")
    print("-" * 40)


if __name__ == "__main__":
    # Test cases representing common dataset fragments
    test_cases = [
        # Full class
        "public class Data { private int x; }",
        # Raw Method
        "public int calculate(int a) { return a * 2; }",
        # Raw Statement
        "if (runningState != State.RUNNING) { throw new IllegalStateException(); }",
        # Invalid Syntax
        "for (int i = 0; i < 10 i++) { ",
    ]

    for snippet in test_cases:
        print(f"Testing Snippet: {snippet[:50]}...")
        run_validator(snippet)
