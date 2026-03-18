import json
import os

input_files = [
    "./output/raw/commons_lang.json",
    "./output/raw/guava.json",
    "./output/raw/spring_framework_v6_rewrite.json",
]
output_dir = "./output/active"

os.makedirs(output_dir, exist_ok=True)

for input_file in input_files:
    if not os.path.exists(input_file):
        print(f"Target missing: {input_file}. Bypassing.")
        continue

    filename = os.path.basename(input_file).replace(".json", "_active.json")
    output_file = os.path.join(output_dir, filename)

    with open(input_file, "r") as infile:
        data = json.load(infile)

    active_commits = []

    for commit in data.get("commits", []):
        refactorings = commit.get("refactorings", [])

        if not refactorings:
            continue

        active_commits.append(
            {"sha1": commit.get("sha1"), "refactorings": refactorings}
        )

    with open(output_file, "w") as outfile:
        json.dump({"commits": active_commits}, outfile, indent=2)

    print(
        f"Extraction complete for {input_file}: {len(active_commits)} commits isolated."
    )
