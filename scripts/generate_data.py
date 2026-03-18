import json
import os

os.makedirs("final_dataset", exist_ok=True)

# Simulate 10 Extract Method (Balanced/Over-represented)
# and 1 Try With Resources (Rare)
test_data = []
for i in range(10):
    test_data.append(
        {
            "type": "Extract Method",
            "before": f"void m{i}() {{ code; }}",
            "after": f"void m{i}() {{ sub(); }} void sub() {{ code; }}",
        }
    )

test_data.append(
    {
        "type": "Try With Resources",
        "before": "Reader r = new Reader(); try { r.read(); } finally { r.close(); }",
        "after": "try (Reader r = new Reader()) { r.read(); }",
    }
)

with open("final_dataset/unified_dataset.json", "w") as f:
    json.dump(test_data, f, indent=4)
