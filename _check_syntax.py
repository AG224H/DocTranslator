"""Check all project Python files for syntax errors."""
import ast
import os

for root in ["app", "tests"]:
    for dirpath, dirnames, filenames in os.walk(root):
        for fn in filenames:
            if fn.endswith(".py"):
                fp = os.path.join(dirpath, fn)
                try:
                    with open(fp, "r", encoding="utf-8") as f:
                        ast.parse(f.read())
                except SyntaxError as e:
                    print(f"SYNTAX: {fp} -> {e}")
print("Done.")
