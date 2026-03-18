import os
import subprocess
import sys
from pathlib import Path

# 1. Environment Setup
JCOFFEE_DIR = Path("repos/JCoffee").resolve()
WORK_DIR = Path("jcoffee_test_env").resolve()
WORK_DIR.mkdir(exist_ok=True)

input_file = WORK_DIR / "BrokenSnippet.java"
output_file = WORK_DIR / "FixedSnippet.java"

# Use a snippet that triggers JCoffee's internal standard library import heuristics
raw_java = """
if (runningState != State.RUNNING) {\n            throw new IllegalStateException(\"Stopwatch is not running.\");\n        }\n        stopTimeNanos = System.nanoTime();\n        stopInstant = Instant.now();\n        splitState = SplitState.SPLIT;\n        splits.add(new Split(label, Duration.ofNanos(stopTimeNanos - startTimeNanos)));\n    }
"""
input_file.write_text(raw_java.strip())

# 2. Path Resolution
input_abs = str(input_file.resolve())
output_abs = str(output_file.resolve())
original_cwd = os.getcwd()

# 3. Native Invocation Imitation
print("Executing precise JCoffee runner imitation...")

try:
    # Explicitly use sys.executable while maintaining the JCoffee argument structure
    runner_command = [sys.executable, "jcoffee_runner.py", input_abs, output_abs, "20"]

    # cwd=str(JCOFFEE_DIR) replaces the need for os.chdir()
    process_result = subprocess.run(
        runner_command, cwd=str(JCOFFEE_DIR), stderr=subprocess.PIPE
    )

    # Exact replication of jcoffee.py line 10 logic
    decoded_stderr = process_result.stderr.decode("utf-8")

    print("=== JCOFFEE DECODED STDERR ===")
    print(decoded_stderr.strip() if decoded_stderr.strip() else "<EMPTY>")

except Exception as e:
    print(f"Execution failure: {e}")
    sys.exit(1)
finally:
    os.chdir(original_cwd)

# 4. Output Verification
if output_file.exists():
    print("=== GENERATED OUTPUT FILE ===")
    print(output_file.read_text())
else:
    print("[-] Output file not generated. Internal heuristics failed.")
