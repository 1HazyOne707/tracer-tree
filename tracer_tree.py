#!/usr/bin/env python3
import json
import sys
from collections import Counter
from pathlib import Path

GREEN = "\033[32m"
RED = "\033[31m"
YELLOW = "\033[33m"
GRAY = "\033[90m"
BLUE = "\033[34m"
RESET = "\033[0m"
BOLD = "\033[1m"

IGNORE_DIRS = {".venv", "__pycache__", ".git", "tracer_logs", "node_modules", ".pytest_cache", ".agents", ".claude", ".wrangler"}

# Files that instrument/report on execution can never see themselves run,
# and pytest-only files run outside run_pipeline.py entirely. Both are
# correctly-unused-by-the-pipeline, not actually dead.
PRESENT_NOT_DEAD = {
    "tracer.py", "run_with_tracer.py", "tracer_tree.py",
    "tracer_tree_debug.py", "sitecustomize.py", "conftest.py",
}
def is_present_not_dead(name, rel_path):
    if name in PRESENT_NOT_DEAD:
        return True
    if rel_path.startswith("tests/") or name.startswith("test_"):
        return True
    return False



def _resolve_project_path(filename, root):
    if not filename or filename.startswith("<"):
        return None
    if filename.startswith("/usr/") or "site-packages" in filename or "dist-packages" in filename:
        return None

    try:
        path = Path(filename)
    except Exception:
        return None

    if not path.is_absolute():
        path = root / path

    try:
        return path.resolve(strict=False)
    except Exception:
        return path


def _is_within_root(path, root):
    try:
        path.relative_to(root)
        return True
    except ValueError:
        return False


def _resolve_module_to_file(module_name, root):
    if not module_name:
        return None

    parts = [part for part in module_name.split(".") if part]
    if not parts:
        return None

    base = root.joinpath(*parts)
    for candidate in (base.with_suffix(".py"), base / "__init__.py"):
        try:
            resolved = candidate.resolve(strict=False)
        except Exception:
            continue
        if resolved.exists() and resolved.is_file():
            return resolved
    return None


def parse_log_summary(log_dir, root):
    """Parse tracer logs and return richer execution and import metadata."""
    summary = {
        "executed_files": set(),
        "imported_files": set(),
        "call_counts": Counter(),
        "import_counts": Counter(),
    }

    log_path = Path(log_dir)
    if not log_path.exists():
        return summary

    root_path = root.resolve()

    for log_file in sorted(log_path.glob("*.jsonl")):
        with open(log_file, "r") as handle:
            for line in handle:
                line = line.strip()
                if not line:
                    continue
                try:
                    entry = json.loads(line)
                except json.JSONDecodeError:
                    continue

                entry_type = entry.get("type")
                payload = entry.get("payload", {}) or {}

                if entry_type == "call":
                    filename = payload.get("file", "")
                    resolved_path = _resolve_project_path(filename, root_path)
                    if not resolved_path or not _is_within_root(resolved_path, root_path):
                        continue
                    if resolved_path.exists() and resolved_path.is_file():
                        resolved_str = str(resolved_path)
                        summary["executed_files"].add(resolved_str)
                        summary["call_counts"][resolved_str] += 1

                elif entry_type == "import":
                    module_name = payload.get("module", "")
                    module_file = _resolve_module_to_file(module_name, root_path)
                    if not module_file or not _is_within_root(module_file, root_path):
                        continue
                    resolved_str = str(module_file)
                    summary["imported_files"].add(resolved_str)
                    summary["import_counts"][resolved_str] += 1

    return summary


def parse_all_logs(log_dir, root):
    """Parse ALL tracer log files and return set of executed file paths."""
    return parse_log_summary(log_dir, root)["executed_files"]


def get_hot_paths(call_counts, root):
    ranked = []
    for path, count in call_counts.items():
        try:
            rel = str(Path(path).relative_to(root))
        except Exception:
            rel = path
        if count > 1:
            ranked.append((rel, count))
    ranked.sort(key=lambda item: (-item[1], item[0]))
    return ranked


def get_file_status(file_path, executed_files, root, call_counts=None, imported_files=None):
    name = file_path.name
    suffix = file_path.suffix.lower()

    if suffix in {".parquet", ".json", ".csv", ".png", ".txt", ".md"}:
        return "data", GRAY

    if suffix == ".py":
        try:
            resolved = str(file_path.resolve(strict=False))
        except Exception:
            resolved = str(file_path.absolute())

        if call_counts and call_counts.get(resolved, 0) > 1:
            return "hot", YELLOW
        if call_counts and call_counts.get(resolved, 0) > 0:
            return "executed", GREEN
        if imported_files and resolved in imported_files:
            return "imported", BLUE
        return "dead", RED

    if name in {"requirements.txt", ".gitignore", "README_FIX.txt", ".envrc"}:
        return "config", YELLOW
    return "other", GRAY


def print_tree(node, executed_files, root, prefix="", is_last=True, call_counts=None, imported_files=None):
    name = node.name
    connector = "└── " if is_last else "├── "

    if node.is_dir():
        print(f"{prefix}{connector}{BOLD}{BLUE}{name}/{RESET}")
        children = [c for c in node.iterdir() if c.name not in IGNORE_DIRS]
        children.sort(key=lambda x: (not x.is_dir(), x.name.lower()))
        new_prefix = prefix + ("    " if is_last else "│   ")
        for i, child in enumerate(children):
            is_last_child = (i == len(children) - 1)
            print_tree(child, executed_files, root, new_prefix, is_last_child, call_counts, imported_files)
    else:
        status, color = get_file_status(node, executed_files, root, call_counts, imported_files)
        icons = {"executed": "✅", "hot": "🔥", "imported": "🔗", "dead": "❌", "data": "📊", "config": "⚙️", "other": "📄"}
        icon = icons.get(status, "📄")
        count_label = ""
        if call_counts:
            try:
                resolved = str(node.resolve(strict=False))
            except Exception:
                resolved = str(node.absolute())
            count = call_counts.get(resolved, 0)
            if count > 1:
                count_label = f" [{count}x]"
            elif count == 1:
                count_label = " [1x]"
        print(f"{prefix}{connector}{color}{icon} {name}{count_label}{RESET}")


def count_stats(node, executed_files, root, call_counts=None, imported_files=None):
    total_py = 0
    executed_py = 0
    dead_py = 0
    imported_py = 0
    data_files = 0

    if node.is_dir():
        for child in node.iterdir():
            if child.name not in IGNORE_DIRS:
                t, e, d, ip, df = count_stats(child, executed_files, root, call_counts, imported_files)
                total_py += t
                executed_py += e
                dead_py += d
                imported_py += ip
                data_files += df
    else:
        status, _ = get_file_status(node, executed_files, root, call_counts, imported_files)
        if node.suffix == ".py":
            total_py += 1
            if status in {"executed", "hot"}:
                executed_py += 1
            elif status == "imported":
                imported_py += 1
            elif status == "dead":
                dead_py += 1
        elif status == "data":
            data_files += 1

    return total_py, executed_py, dead_py, imported_py, data_files


def list_dead(node, executed_files, root, call_counts=None, imported_files=None):
    dead = []
    if node.is_dir():
        for child in node.iterdir():
            if child.name not in IGNORE_DIRS:
                dead.extend(list_dead(child, executed_files, root, call_counts, imported_files))
    else:
        status, _ = get_file_status(node, executed_files, root, call_counts, imported_files)
        if status == "dead":
            try:
                rel = str(node.relative_to(root))
            except Exception:
                rel = str(node)
            dead.append(rel)
    return dead


def main():
    root = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(".")
    log_dir = sys.argv[2] if len(sys.argv) > 2 else "tracer_logs"
    if not root.exists():
        print(f"Error: {root} does not exist")
        sys.exit(1)

    root_path = root.resolve()

    print(f"\n{BOLD}TRACER + TREE MERGER{RESET}")
    print(f"Project: {root_path}")
    print(f"Tracer logs: {log_dir}")
    print("=" * 50)

    summary = parse_log_summary(log_dir, root_path)
    executed_files = summary["executed_files"]
    call_counts = summary["call_counts"]
    imported_files = summary["imported_files"]
    import_counts = summary["import_counts"]

    print(f"\nFound {len(executed_files)} unique executed file paths across all tracer logs\n")

    sample = sorted(executed_files)[:10]
    if sample:
        print("Sample executed files:")
        for f in sample:
            print(f"  {GREEN}{f}{RESET}")
        if len(executed_files) > 10:
            print(f"  ... and {len(executed_files) - 10} more")
        print()

    total_py, executed_py, dead_py, imported_py, data_files = count_stats(root_path, executed_files, root_path, call_counts, imported_files)
    print_tree(root_path, executed_files, root_path, call_counts=call_counts, imported_files=imported_files)

    print(f"\n{'=' * 50}")
    print(f"{BOLD}SUMMARY{RESET}")
    print(f"  {GREEN}✅ Executed .py files: {executed_py}{RESET}")
    print(f"  {BLUE}🔗 Imported-but-not-executed .py files: {imported_py}{RESET}")
    print(f"  {YELLOW}🔥 Hot .py files (called more than once): {sum(1 for count in call_counts.values() if count > 1)}{RESET}")
    print(f"  {RED}❌ Dead .py files: {dead_py}{RESET}")
    print(f"  {GRAY}📊 Data files: {data_files}{RESET}")
    print(f"  Total Python files: {total_py}")
    if total_py > 0:
        exec_pct = (executed_py / total_py) * 100
        print(f"  Execution coverage: {exec_pct:.1f}%")

    hot_paths = get_hot_paths(call_counts, root_path)
    if hot_paths:
        print(f"\n{BOLD}Hot paths:{RESET}")
        for path, count in hot_paths[:10]:
            print(f"  {YELLOW}🔥 {path} ({count} calls){RESET}")

    if import_counts:
        print(f"\n{BOLD}Most-imported modules:{RESET}")
        for path, count in sorted(import_counts.items(), key=lambda item: (-item[1], item[0]))[:10]:
            try:
                rel = str(Path(path).relative_to(root_path))
            except Exception:
                rel = path
            print(f"  {BLUE}🔗 {rel} ({count} imports){RESET}")

    print(f"\n{BOLD}Key Dead Code:{RESET}")
    dead_files = list_dead(root_path, executed_files, root_path, call_counts, imported_files)
    for f in dead_files[:15]:
        print(f"  {RED}❌ {f}{RESET}")
    if len(dead_files) > 15:
        print(f"  {GRAY}... and {len(dead_files) - 15} more{RESET}")
    print()


if __name__ == "__main__":
    main()
