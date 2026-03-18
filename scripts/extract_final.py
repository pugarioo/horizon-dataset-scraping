import json
import os
import random

import lizard
from git import Repo
from tqdm import tqdm

# Configuration
TARGETS = {
    "./output/active/commons_lang_active.json": {
        "repo": "./repos/commons-lang",
        "label": "commons-lang",
    },
    "./output/active/guava_active.json": {"repo": "./repos/guava", "label": "guava"},
    "./output/active/spring_framework_v6_rewrite_active.json": {
        "repo": "./repos/spring-framework",
        "label": "spring-framework",
    },
}

OUTPUT_FILE = "./final-dataset/unified_dataset.json"
MAX_TOKENS = 1024
RENAME_CAP = 1000
LOGIC_MIN_CC = 2

LOGIC_TYPES = {
    "Extract Method",
    "Inline Method",
    "Move And Inline Method",
    "Split Method",
    "Split Conditional",
    "Merge Conditional",
    "Invert Condition",
    "Replace Conditional With Ternary",
    "Extract Variable",
    "Inline Variable",
    "Split Variable",
    "Merge Variable",
    "Parameterize Variable",
    "Replace Variable With Attribute",
    "Replace Attribute With Variable",
    "Add Parameter",
    "Remove Parameter",
    "Reorder Parameter",
    "Replace Loop With Pipeline",
    "Replace Pipeline With Loop",
    "Replace Anonymous With Lambda",
    "Try With Resources",
}

NAMING_TYPES = {
    "Rename Method",
    "Rename Variable",
    "Rename Parameter",
    "Rename Attribute",
}


def analyze_complexity(code_string):
    try:
        analysis = lizard.analyze_file.analyze_source_code("mock.java", code_string)
        return (
            max(func.cyclomatic_complexity for func in analysis.function_list)
            if analysis.function_list
            else 1
        )
    except:
        return 0


def estimate_tokens(text):
    return len(text.split()) + text.count("{") + text.count("}") + text.count(";")


os.makedirs(os.path.dirname(OUTPUT_FILE), exist_ok=True)

all_extracted_data = []  # The list that will become our JSON Array
rename_count = 0
logic_count = 0

try:
    for json_path, config in TARGETS.items():
        if not os.path.exists(json_path):
            continue
        repo = Repo(config["repo"])

        with open(json_path, "r") as f:
            commits = json.load(f).get("commits", [])

        for commit in tqdm(commits, desc=f"Extracting {config['label']}"):
            sha = commit.get("sha1") or commit.get("commit_sha")

            for ref in commit.get("refactorings", []):
                ref_type = ref.get("type")
                is_naming = ref_type in NAMING_TYPES
                is_logic = ref_type in LOGIC_TYPES

                if not is_naming and not is_logic:
                    continue

                if is_naming and rename_count >= RENAME_CAP:
                    continue

                l_locs, r_locs = (
                    ref.get("leftSideLocations", []),
                    ref.get("rightSideLocations", []),
                )
                if not l_locs or not r_locs:
                    continue
                l, r = l_locs[0], r_locs[0]

                try:
                    b_raw = repo.git.show(f"{sha}^:{l['filePath']}").splitlines()
                    before_code = "\n".join(b_raw[l["startLine"] - 1 : l["endLine"]])

                    tokens = estimate_tokens(before_code)
                    if tokens > MAX_TOKENS:
                        continue
                    b_cc = analyze_complexity(before_code)

                    a_raw = repo.git.show(f"{sha}:{r['filePath']}").splitlines()
                    after_code = "\n".join(a_raw[r["startLine"] - 1 : r["endLine"]])
                    a_cc = analyze_complexity(after_code)

                    delta = b_cc - a_cc

                    should_include = False
                    if is_naming:
                        should_include = True
                    elif is_logic and (delta > 0 or b_cc >= LOGIC_MIN_CC):
                        should_include = True

                    if should_include:
                        all_extracted_data.append(
                            {
                                "repo": config["label"],
                                "type": ref_type,
                                "sha": sha,
                                "b_cc": b_cc,
                                "a_cc": a_cc,
                                "delta": delta,
                                "tokens": tokens,
                                "before": before_code,
                                "after": after_code,
                            }
                        )
                        if is_naming:
                            rename_count += 1
                        else:
                            logic_count += 1
                except:
                    continue

finally:
    # This block runs even if you press Ctrl+C
    print(f"\nSaving {len(all_extracted_data)} items to {OUTPUT_FILE}...")
    with open(OUTPUT_FILE, "w") as outfile:
        json.dump(all_extracted_data, outfile, indent=4)

    print(f"\nFinal Dataset Summary:")
    print(f"- Logic Improvements: {logic_count}")
    print(f"- Capped Renames: {rename_count}")
    print(f"Total: {len(all_extracted_data)}")
