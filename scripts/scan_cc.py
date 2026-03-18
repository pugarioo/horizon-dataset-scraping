import json
import os
from collections import Counter

import lizard
from git import Repo
from tqdm import tqdm

TARGETS = {
    "./output/active/commons_lang_active.json": "./repos/commons-lang",
    "./output/active/guava_active.json": "./repos/guava",
    "./output/active/spring_framework_v6_rewrite_active.json": "./repos/spring-framework",
}


def analyze_complexity(code_string):
    try:
        # lizard needs a mock filename to determine the language (Java)
        analysis = lizard.analyze_file.analyze_source_code("mock.java", code_string)
        if not analysis.function_list:
            return 1
        return max(func.cyclomatic_complexity for func in analysis.function_list)
    except Exception:
        return 0


cc_distribution = Counter()
total_refactorings = 0

for json_path, repo_dir in TARGETS.items():
    if not os.path.exists(json_path) or not os.path.exists(repo_dir):
        print(f"Skipping: {json_path} or {repo_dir} not found.")
        continue

    repo = Repo(repo_dir)
    with open(json_path, "r") as f:
        data = json.load(f)
        commits = data.get("commits", [])

        for commit in tqdm(commits, desc=f"Scanning {os.path.basename(json_path)}"):
            sha = commit.get("sha1") or commit.get("commit_sha")
            parent_sha = f"{sha}^"

            for ref in commit.get("refactorings", []):
                # FIX: Check if list exists and has elements to avoid IndexError
                left_locs = ref.get("leftSideLocations", [])
                if not left_locs:
                    continue

                left = left_locs[0]
                file_path = left.get("filePath")
                start_line = left.get("startLine")
                end_line = left.get("endLine")

                # Verify all required keys are present
                if not all([file_path, start_line, end_line]):
                    continue

                try:
                    # Fetching from git blob
                    content = repo.git.show(f"{parent_sha}:{file_path}")
                    lines = content.splitlines()

                    # Ensure lines exist for the specified range
                    code = "\n".join(lines[start_line - 1 : end_line])

                    if not code.strip():
                        continue

                    cc = analyze_complexity(code)
                    cc_distribution[cc] += 1
                    total_refactorings += 1
                except Exception:
                    # Likely file move or deletion in previous commit
                    continue

# Display Results
if total_refactorings == 0:
    print("No valid refactorings found to analyze.")
else:
    print("\n" + "=" * 45)
    print(f"{'CYCLOMATIC COMPLEXITY DISTRIBUTION':^45}")
    print("=" * 45)
    print(f"{'CC Score':<12} | {'Count':<12} | {'Percentage'}")
    print("-" * 45)

    for cc in sorted(cc_distribution.keys()):
        count = cc_distribution[cc]
        percent = (count / total_refactorings) * 100
        print(f"{cc:<12} | {count:<12} | {percent:.2f}%")

    print("=" * 45)
    print(f"Total analyzed instances: {total_refactorings}")
