import json
import sys

# Define target paths
file1_path = './raw_output/guava.json'
file2_path = './raw_output/guava_part2.json'
output_path = './raw_output/guava_merged.json'

try:
    with open(file1_path, 'r') as f1, open(file2_path, 'r') as f2:
        data1 = json.load(f1)
        data2 = json.load(f2)
except FileNotFoundError as e:
    print(f"File resolution failure: {e}")
    sys.exit(1)

# Extract and concatenate commit arrays
commits1 = data1.get('commits', [])
commits2 = data2.get('commits', [])
combined_commits = commits1 + commits2

# Construct valid JSON structure
combined_data = {'commits': combined_commits}

with open(output_path, 'w') as out:
    json.dump(combined_data, out, indent=2)

print(f"Merge execution complete. Total commits aggregated: {len(combined_commits)}")
