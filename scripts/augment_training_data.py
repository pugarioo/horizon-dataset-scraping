import json
import os
import re

import javalang
from tqdm import tqdm

# --- CONFIGURATION ---
REPO_ROOT = "./repos"  # Path to your source Java files
INPUT_JSON = "./final-dataset/unified_dataset.json"
OUTPUT_JSON = "./final-dataset/preprocessed/augmented_train_ready.json"


class SignatureScooper:
    def __init__(self, repo_path):
        self.repo_path = repo_path
        self.cache = {}

    def get_class_stubs(self, class_name):
        """Finds a class and extracts its method signatures as stubs."""
        if class_name in self.cache:
            return self.cache[class_name]

        file_path = self._find_java_file(class_name)
        if not file_path:
            return None

        try:
            with open(file_path, "r", encoding="utf-8") as f:
                content = f.read()
                tree = javalang.parse.parse(content)

            stubs = []
            for _, node in tree.filter(javalang.tree.MethodDeclaration):
                # Extract modifiers, return type, name, and parameters
                modifiers = " ".join(node.modifiers)
                ret_type = node.return_type.name if node.return_type else "void"
                params = ", ".join([f"{p.type.name} {p.name}" for p in node.parameters])
                stubs.append(f"    {modifiers} {ret_type} {node.name}({params});")

            formatted = f"class {class_name} {{\n" + "\n".join(stubs) + "\n}"
            self.cache[class_name] = formatted
            return formatted
        except Exception:
            return None

    def _find_java_file(self, class_name):
        for root, _, files in os.walk(self.repo_path):
            if f"{class_name}.java" in files:
                return os.path.join(root, f"{class_name}.java")
        return None


def extract_potential_classes(code):
    """Uses regex to find capitalized words that look like Java classes."""
    return set(re.findall(r"\b[A-Z][a-zA-Z0-9]+\b", code))


def process_dataset():
    scooper = SignatureScooper(REPO_ROOT)

    with open(INPUT_JSON, "r") as f:
        data = json.load(f)

    augmented_data = []

    print(f"🚀 Scooping signatures for {len(data)} samples...")
    for item in tqdm(data):
        # 1. Identify classes mentioned in the 'before' snippet
        referenced_classes = extract_potential_classes(item["before"])

        # 2. Scoop signatures for those classes
        context_blocks = []
        for cls in referenced_classes:
            stub = scooper.get_class_stubs(cls)
            if stub:
                context_blocks.append(stub)

        # 3. Format the Augmented Prompt
        context_str = "\n".join(context_blocks)

        augmented_input = (
            f"/* CONTEXT SIGNATURES */\n{context_str}\n\n"
            f"/* TARGET CODE */\n{item['before']}\n\n"
            f"/* INSTRUCTION */\nRefactor this code using {item['type']}."
        )

        # 4. Save to new structure
        augmented_data.append(
            {
                "instruction": item["type"],
                "input": augmented_input,
                "output": item["after"],  # Output remains the CLEAN snippet
            }
        )

    with open(OUTPUT_JSON, "w") as f:
        json.dump(augmented_data, f, indent=4)

    print(f"\n✅ Preprocessing complete. Saved to: {OUTPUT_JSON}")


if __name__ == "__main__":
    process_dataset()
