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
        analysis = lizard.analyze_file.analyze_source_code("mock.java", code_string)
        if not analysis.function_list:
            return 1
        return max(func.cyclomatic_complexity for func in analysis.function_list)
    except:
        return 0


# Trackers
before_dist = Counter()
after_dist = Counter()
delta_dist = Counter()
total_instances = 0

for json_path, repo_dir in TARGETS.items():
    if not os.path.exists(json_path) or not os.path.exists(repo_dir):
        continue

    repo = Repo(repo_dir)
    with open(json_path, "r") as f:
        data = json.load(f)
        commits = data.get("commits", [])

        for commit in tqdm(commits, desc=f"Scanning {os.path.basename(json_path)}"):
            sha = commit.get("sha1") or commit.get("commit_sha")
            parent_sha = f"{sha}^"

            for ref in commit.get("refactorings", []):
                left_locs = ref.get("leftSideLocations", [])
                right_locs = ref.get("rightSideLocations", [])

                if not left_locs or not right_locs:
                    continue

                l, r = left_locs[0], right_locs[0]

                try:
                    # Analyze BEFORE
                    before_raw = repo.git.show(f"{parent_sha}:{l.get('filePath')}")
                    before_lines = before_raw.splitlines()
                    before_code = "\n".join(
                        before_lines[l.get("startLine") - 1 : l.get("endLine")]
                    )
                    b_cc = analyze_complexity(before_code)

                    # Analyze AFTER
                    after_raw = repo.git.show(f"{sha}:{r.get('filePath')}")
                    after_lines = after_raw.splitlines()
                    after_code = "\n".join(
                        after_lines[r.get("startLine") - 1 : r.get("endLine")]
                    )
                    a_cc = analyze_complexity(after_code)

                    # Store results
                    before_dist[b_cc] += 1
                    after_dist[a_cc] += 1
                    delta_dist[b_cc - a_cc] += 1
                    total_instances += 1
                except:
                    continue

# Display Results
print("\n" + "=" * 50)
print(f"{'CC SCAN RESULTS (BEFORE vs AFTER)':^50}")
print("=" * 50)
print(f"{'CC Score':<10} | {'Before Count':<15} | {'After Count':<15}")
print("-" * 50)

all_scores = sorted(set(before_dist.keys()) | set(after_dist.keys()))
for cc in all_scores:
    if cc > 20:
        continue  # Truncate long tail for readability
    print(f"{cc:<10} | {before_dist[cc]:<15} | {after_dist[cc]:<15}")

print("\n" + "=" * 50)
print(f"{'COMPLEXITY DELTA (Before - After)':^50}")
print("=" * 50)
print("A positive delta means complexity was reduced.")
print("-" * 50)
for delta in sorted(delta_dist.keys()):
    if delta_dist[delta] > 10:  # Only show significant changes
        print(f"Delta {delta:>3}: {delta_dist[delta]:<10} instances")

print(f"\nTotal instances analyzed: {total_instances}")
