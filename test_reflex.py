# test_reflex.py
import json
from reflex_router import match_system_reflex

try:
    from skill_test import execute_test_skill
except ImportError:
    from skill_test import execute_test_skill  # Fallback if saved without 's'

print("Type any command to test regex + skills_test (type 'q' to quit):\n")

while True:
    cmd = input("You > ").strip()
    if cmd.lower() in ["q", "quit", "exit"]:
        break

    match = match_system_reflex(cmd)
    if not match:
        print("❌ No regex match (would go to Spark Brain)\n")
        continue

    print(f"⚡ Matched: {match[0]['skill']} -> {json.dumps(match[0]['args'])}")
    if input("   Execute on Windows? (y/n): ").strip().lower() == "y":
        print(f"✅ Result : {execute_test_skill(match[0])}\n")
    else:
        print("⏭️  Skipped\n")