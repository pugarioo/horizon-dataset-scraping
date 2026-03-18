import json
import random
from collections import Counter
from pathlib import Path

from tqdm import tqdm

# 1. Configuration
INPUT_PATH = "final-dataset/unified_dataset.json"
OUTPUT_PATH = "final-dataset/training_dataset.jsonl"

# 2. Instruction Dictionary (5 variants per type)
INSTRUCTIONS = {
    "Extract Method": [
        "Extract the selected code block into a new private method.",
        "Refactor this code by moving the cohesive logic into its own dedicated method.",
        "Simplify the current method by extracting complex inner logic into a helper method.",
        "Identify the distinct operation in this snippet and extract it into a separate method declaration.",
        "Could you please extract the logic from this block into a new method?",
    ],
    "Add Parameter": [
        "Add the specified parameter to the method signature.",
        "Extend the method definition by including an additional parameter to pass required data.",
        "Improve the method's flexibility by adding a new parameter to handle external state.",
        "The current method needs more context; add the required parameter to its signature.",
        "I need this method to accept an extra value. Please add a new parameter to it.",
    ],
    "Rename Method": [
        "Rename the following method to better reflect its purpose.",
        "Update the method identifier to a name that clarifies its underlying logic.",
        "Improve code self-documentation by choosing a clearer name for this method.",
        "The current name is ambiguous given the class context; please rename it appropriately.",
        "Can you suggest and apply a more intuitive name for this method?",
    ],
    "Rename Parameter": [
        "Rename the specified method parameter.",
        "Change the name of the parameter to better describe the data it represents.",
        "Enhance the readability of the method signature by renaming its parameters.",
        "This parameter name is too generic; rename it to match the actual variable usage.",
        "Let's make this method signature clearer. Rename the parameter to something more descriptive.",
    ],
    "Rename Variable": [
        "Rename the local variable for better clarity.",
        "Update the name of this local variable to reflect its current role in the block.",
        "Eliminate confusion by giving this local variable a more specific name.",
        "The variable 'temp' is used for a specific calculation; rename it to reflect that purpose.",
        "I'd like to rename this variable to make the logic easier to follow.",
    ],
    "Replace Anonymous With Lambda": [
        "Convert the anonymous class implementation into a lambda expression.",
        "Refactor this functional interface implementation from an anonymous class to a concise lambda.",
        "Simplify the syntax and reduce boilerplate by using a lambda instead of an anonymous inner class.",
        "This single-method interface is a perfect candidate for lambda syntax; please convert it.",
        "Modernize this code by replacing the anonymous inner class with a clean lambda expression.",
    ],
    "Inline Method": [
        "Inline the body of the following method and remove its declaration.",
        "Replace all calls to the specified method with its actual implementation.",
        "Simplify the class structure by merging the target method's logic directly into its callers.",
        "This method is trivial and only used once; inline its content to remove redundancy.",
        "Let's get rid of this tiny method. Please inline its logic into the caller.",
    ],
    "Rename Attribute": [
        "Rename the class attribute (field) to a more appropriate name.",
        "Update the name of this class field and all its references throughout the file.",
        "Align the attribute's name with its purpose within the class hierarchy.",
        "This field's role has changed; rename the attribute to better describe the state it holds.",
        "I want to rename this class field. Make sure to update all the getters and setters too.",
    ],
    "Extract Variable": [
        "Direct: Extract the following expression into a local variable.",
        "Descriptive: Improve clarity by assigning a complex sub-expression to a well-named local variable.",
        "Goal-Oriented: Reduce cognitive load by breaking down a complex line into labeled variables.",
        "Contextual: This calculation is repeated; extract it into a variable to make the code cleaner.",
        "Conversational: Can you pull this part of the expression out into its own variable?",
    ],
    "Move And Inline Method": [
        "Move the method to the target class and then inline it into the new callers.",
        "Relocate this logic to its primary dependent class and merge it into the calling site.",
        "Eliminate an unnecessary method call across class boundaries by moving and inlining.",
        "This method belongs in the neighbor class. Move it there and inline it to simplify the API.",
        "Let's move this logic to the target class and then just inline it there.",
    ],
    "Invert Condition": [
        "Invert the boolean logic of the following conditional statement.",
        "Flip the if-statement condition and swap the logic in the corresponding blocks.",
        "Improve readability by handling the negative case first (Guard Clause).",
        "The current condition is hard to read; inverting it will allow for earlier returns.",
        "Please flip this 'if' condition and rearrange the code blocks accordingly.",
    ],
    "Split Method": [
        "Split this method into two or more smaller, focused methods.",
        "Divide the logic of this large method into several methods based on responsibility.",
        "Adhere to the Single Responsibility Principle by splitting this multi-purpose method.",
        "This method is doing too much; split it into distinct steps with their own method signatures.",
        "This function is getting too long. Can you split it into smaller, manageable pieces?",
    ],
    "Merge Conditional": [
        "Merge the sequential conditional checks into a single statement.",
        "Combine multiple if-statements that lead to the same result using logical operators.",
        "Reduce code duplication by consolidating identical outcomes into one conditional.",
        "Since these three checks all return the same value, merge them into one compound condition.",
        "These 'if' blocks all do the same thing. Let's merge them into a single condition.",
    ],
    "Replace Conditional With Ternary": [
        "Refactor the if-else block into a single ternary expression.",
        "Convert this simple conditional assignment into a concise ternary operator.",
        "Make the code more compact by using a ternary expression for simple assignments.",
        "This logic just assigns a value based on a condition; a ternary would be much cleaner here.",
        "Can you turn this 'if-else' into a one-line ternary expression?",
    ],
    "Split Conditional": [
        "Split the compound conditional into nested if-statements.",
        "Break down the complex logical expression into separate, nested conditional checks.",
        "Improve debuggability by splitting the combined condition into individual steps.",
        "The current line is too complex; split the conditions so we can handle each case separately.",
        "This condition is too long. Let's split it up into simpler, nested 'if' statements.",
    ],
    "Try With Resources": [
        "Refactor the code to use a try-with-resources block for automatic resource management.",
        "Replace the manual 'finally' block and close calls with a modern try-with-resources structure.",
        "Ensure safe resource handling and prevent leaks by using try-with-resources.",
        "This stream needs to be closed properly; convert the old try-finally pattern to try-with-resources.",
        "Update this code to use the modern 'try-with-resources' syntax for closing the connection.",
    ],
}


def generate_balanced_dataset():
    input_file = Path(INPUT_PATH)
    if not input_file.exists():
        print(f"[-] FATAL: File not found at {INPUT_PATH}")
        return

    with open(input_file, "r", encoding="utf-8") as f:
        raw_data = json.load(f)

    # 1. FIND THE LIST (Handles nested RefactoringMiner formats)
    dataset = []
    if isinstance(raw_data, list):
        dataset = raw_data
    elif isinstance(raw_data, dict):
        if "commits" in raw_data:
            for commit in raw_data["commits"]:
                dataset.extend(commit.get("refactorings", []))
        elif "refactorings" in raw_data:
            dataset = raw_data["refactorings"]
        else:
            # Try to find any list in the dict
            for val in raw_data.values():
                if isinstance(val, list):
                    dataset = val
                    break

    if not dataset:
        print("[-] FATAL: Could not find a list of refactorings in the JSON.")
        return

    print(f"[+] Found {len(dataset)} entries. Analyzing types...")

    # 2. ANALYZE DISTRIBUTION
    def get_val(item, keys):
        for k in keys:
            if k in item:
                return item[k]
        return None

    # Supported Keys
    TYPE_KEYS = ["type", "refactoring_type"]
    BEFORE_KEYS = ["before", "sourceCodeBefore", "leftSideLocation"]
    AFTER_KEYS = ["after", "sourceCodeAfter", "rightSideLocation"]

    type_counts = Counter([get_val(i, TYPE_KEYS) for i in dataset])
    final_jsonl = []

    # 3. TRANSFORMATION LOOP
    for item in tqdm(dataset, desc="Processing"):
        ref_type = get_val(item, TYPE_KEYS)
        code_before = get_val(item, BEFORE_KEYS)
        code_after = get_val(item, AFTER_KEYS)

        # Skip if essential data is missing
        if not all([ref_type, code_before, code_after]):
            continue

        variants = INSTRUCTIONS.get(ref_type, ["Refactor this Java code."])
        count = type_counts[ref_type]

        # Balancing Logic
        if count > 500:
            selected_instrs = [random.choice(variants)]
        elif count < 50:
            selected_instrs = variants  # Augment rare types
        else:
            selected_instrs = [random.choice(variants)]

        for instr in selected_instrs:
            final_jsonl.append(
                {
                    "instruction": instr,
                    "input": str(code_before),
                    "output": str(code_after),
                }
            )

    # 4. SAVE
    if final_jsonl:
        random.shuffle(final_jsonl)
        with open(OUTPUT_PATH, "w", encoding="utf-8") as f:
            for entry in final_jsonl:
                f.write(json.dumps(entry) + "\n")
        print(f"\n[+] SUCCESS: Saved {len(final_jsonl)} samples to {OUTPUT_PATH}")
    else:
        print(
            "\n[-] FAILED: No valid samples were generated. Check your JSON field names."
        )


if __name__ == "__main__":
    generate_balanced_dataset()
