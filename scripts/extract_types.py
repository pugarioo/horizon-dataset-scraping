import json
from collections import Counter
from pathlib import Path

DATASET_PATH = "final-dataset/unified_dataset.json"


def analyze_refactoring_types():
    file_path = Path(DATASET_PATH)
    if not file_path.exists():
        print(f"Error: File not found at {DATASET_PATH}")
        return

    with open(file_path, "r", encoding="utf-8") as f:
        try:
            data = json.load(f)
        except json.JSONDecodeError:
            print("Error: Invalid JSON format.")
            return

    types = []

    # Case 1: RefactoringMiner standard export (commits -> refactorings)
    if isinstance(data, dict) and "commits" in data:
        for commit in data["commits"]:
            for ref in commit.get("refactorings", []):
                ref_type = ref.get("type")
                if ref_type:
                    types.append(ref_type)

    # Case 2: Flat list structure
    elif isinstance(data, list):
        for entry in data:
            ref_type = entry.get("type") or entry.get("refactoring_type")
            if ref_type:
                types.append(ref_type)

    if not types:
        print("No refactoring types detected.")
        return

    type_counts = Counter(types)

    print(f"{'Refactoring Type':<45} | {'Count':<6}")
    print("-" * 55)
    for ref_type, count in type_counts.most_common():
        print(f"{ref_type:<45} | {count:<6}")


if __name__ == "__main__":
    analyze_refactoring_types()
