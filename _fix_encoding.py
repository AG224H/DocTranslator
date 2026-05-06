"""Fix mojibake encoding in Python source files.

The original UTF-8 Chinese text was interpreted as GBK bytes,
then re-encoded as UTF-8. Reversal: encode as GBK, decode as UTF-8.
"""
import ast
import os
import sys


def fix_mojibake(text: str) -> str:
    """Reverse GBK-garbled-into-UTF8 back to proper Chinese."""
    try:
        raw = text.encode("gbk", errors="ignore")
        return raw.decode("utf-8", errors="ignore")
    except Exception:
        return text


def fix_file(filepath: str) -> bool:
    """Fix mojibake in a Python file. Returns True if changes were made."""
    with open(filepath, "r", encoding="utf-8") as f:
        content = f.read()

    # Only fix if it has syntax issues with private-use chars
    has_problem = any(
        ord(c) >= 0xE000 and ord(c) <= 0xF8FF for c in content
    ) or "€" in content

    if not has_problem:
        return False

    # Try global fix
    repaired = fix_mojibake(content)

    # Verify it's valid Python now
    try:
        ast.parse(repaired)
    except SyntaxError:
        # Global fix didn't work; try line-by-line for docstrings/comments only
        return _fix_targeted(filepath, content)

    if repaired == content:
        return False

    with open(filepath, "w", encoding="utf-8") as f:
        f.write(repaired)
    return True


def _fix_targeted(filepath: str, content: str) -> bool:
    """Fix mojibake in docstrings and comments only, leave code intact."""
    lines = content.split("\n")
    fixed_lines = []
    changed = False

    for line in lines:
        stripped = line.lstrip()
        # Only fix comment lines and docstrings (marked by # or triple quotes)
        is_comment = stripped.startswith("#")
        is_docstring = stripped.startswith('"""') or stripped.startswith("'''")

        if is_comment or is_docstring:
            indent = line[: len(line) - len(stripped)]
            fixed = fix_mojibake(stripped)
            if fixed != stripped:
                fixed_lines.append(indent + fixed)
                changed = True
                continue

        fixed_lines.append(line)

    if changed:
        with open(filepath, "w", encoding="utf-8") as f:
            f.write("\n".join(fixed_lines))

    return changed


if __name__ == "__main__":
    for root in ["app", "tests"]:
        for dirpath, dirnames, filenames in os.walk(root):
            for fn in filenames:
                if fn.endswith(".py"):
                    fp = os.path.join(dirpath, fn)
                    if fix_file(fp):
                        print(f"Fixed: {fp}")

    # Verify all clean
    bad = []
    for root in ["app"]:
        for dirpath, dirnames, filenames in os.walk(root):
            for fn in filenames:
                if fn.endswith(".py"):
                    fp = os.path.join(dirpath, fn)
                    try:
                        with open(fp, "r", encoding="utf-8") as f:
                            ast.parse(f.read())
                    except SyntaxError as e:
                        bad.append((fp, str(e)))

    if bad:
        print(f"\n{len(bad)} files still have syntax errors:")
        for f, err in bad:
            print(f"  {f}: {err}")
    else:
        print("\nAll files clean!")
