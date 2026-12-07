#!/usr/bin/env python3
import sys
import json
from pathlib import Path

GREEN = "\033[32m"
RED = "\033[31m"
GRAY = "\033[90m"
BLUE = "\033[34m"
RESET = "\033[0m"
BOLD = "\033[1m"

def main():
    log_dir = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("tracer_logs")

    print(f"{BOLD}TRACER LOG DEBUG{RESET}")
    print(f"Reading from: {log_dir.absolute()}")
    print("=" * 50)

    if not log_dir.exists():
        print(f"{RED}Directory not found{RESET}")
        return

    log_files = list(log_dir.glob("*.jsonl"))
    print(f"Found {len(log_files)} log files")

    for lf in log_files:
        print(f"\n{BOLD}{lf.name}{RESET}")
        print("-" * 40)

        call_modules = set()
        import_modules = set()
        other_types = set()

        with open(lf, "r") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    entry = json.loads(line)
                    etype = entry.get("type", "")
                    payload = entry.get("payload", {})

                    if etype == "call":
                        func = payload.get("function", "")
                        if func and not func.startswith("importlib.") and not func.startswith("runpy.") and not func.startswith("__main__."):
                            # Extract module part
                            parts = func.split(".")
                            if len(parts) >= 2:
                                mod = "/".join(parts[:-1])
                                call_modules.add(mod)
                    elif etype == "import":
                        mod = payload.get("module", "")
                        if mod and not mod.startswith("importlib") and not mod.startswith("runpy") and not mod.startswith("json") and not mod.startswith("pathlib") and not mod.startswith("sys") and not mod.startswith("os") and not mod.startswith("datetime") and not mod.startswith("uuid") and not mod.startswith("pandas") and not mod.startswith("numpy"):
                            import_modules.add(mod.replace(".", "/"))
                    else:
                        other_types.add(etype)

                except json.JSONDecodeError:
                    continue

        print(f"\nCall modules ({len(call_modules)}):")
        for m in sorted(call_modules)[:20]:
            print(f"  {GREEN}{m}{RESET}")
        if len(call_modules) > 20:
            print(f"  ... and {len(call_modules) - 20} more")

        print(f"\nImport modules ({len(import_modules)}):")
        for m in sorted(import_modules)[:20]:
            print(f"  {BLUE}{m}{RESET}")
        if len(import_modules) > 20:
            print(f"  ... and {len(import_modules) - 20} more")

        print(f"\nOther event types: {sorted(other_types)}")

        # Now check which files in the tree match
        print(f"\n{BOLD}MATCHING AGAINST TREE{RESET}")
        root = Path(".")
        matched = 0
        unmatched = 0

        all_modules = call_modules | import_modules

        for py_file in root.rglob("*.py"):
            if "__pycache__" in str(py_file):
                continue
            rel = py_file.relative_to(root)
            parts = list(rel.parts)
            if parts[-1].endswith(".py"):
                parts[-1] = parts[-1][:-3]
            if parts[-1] == "__init__":
                parts = parts[:-1]
            file_mod = "/".join(parts)

            found = False
            for mod in all_modules:
                if mod == file_mod or mod.startswith(file_mod + "/") or file_mod.startswith(mod + "/"):
                    found = True
                    break

            if found:
                matched += 1
                status = f"{GREEN}✅{RESET}"
            else:
                unmatched += 1
                status = f"{RED}❌{RESET}"

            if py_file.name in ["run_pipeline.py", "decision_engine.py", "agent_brain.py", "historical_agent_simulator.py", "historical_learning_simulator.py"]:
                print(f"  {status} {rel} -> module='{file_mod}'")

        print(f"\nMatched: {matched}, Unmatched: {unmatched}")

if __name__ == "__main__":
    main()
