# Tracer Tree

Tracer Tree is a small Python runtime-observation toolkit. It combines a function/import/file-activity tracer with a source-tree report that relates recorded execution to files in a project.

## Components

- `tracer.py` — installs Python tracing and records JSONL events for function calls and returns, imports, and file opens/reads/writes. It also records call counts, durations, and file summaries.
- `run_with_tracer.py` — starts the tracer and runs a target Python entry point.
- `tracer_tree.py` — reads tracer JSONL logs and prints a project tree with observed execution, repeated-call, import, and unobserved-file classifications, plus summary statistics and hot paths.
- `tracer_tree_debug.py` — diagnostic view of modules observed in tracer logs and their possible matches in a source tree.
- `tests/test_tracer_tree.py` — focused tests for log parsing, import/call counts, and hot-path ranking.

## Usage

Run a Python entry point with tracing enabled:

```bash
python run_with_tracer.py path/to/entry_point.py
```

By default, logs are written under `tracer_logs/` in the current working directory.

Analyze the source tree against those logs:

```bash
python tracer_tree.py path/to/project [path/to/tracer_logs]
```

Inspect the log contents and module matches:

```bash
python tracer_tree_debug.py [path/to/tracer_logs]
```

Run the included tests:

```bash
python -m pytest -q -p no:cacheprovider tests/test_tracer_tree.py
```

The implementation currently uses only the Python standard library at runtime. `pytest` is needed to run the tests.

## Interpretation and limitations

- The report describes activity observed in the supplied logs; it is not a complete static call graph or proof of code reachability.
- A file classified as `dead` means no qualifying call/import was found in those logs. It does not prove the file is unreachable in other runs or execution modes.
- Tracing is based on Python's tracing hooks and selected runtime hooks. It does not observe every possible native extension, filesystem API, or process execution path.
- The tracer records argument previews and filesystem paths. Treat generated logs as potentially sensitive: inspect them before sharing, and do not commit real `tracer_logs/` data by default.
- This initial repository preserves the existing implementation. Its behavior and limitations should be validated further before relying on its output for coverage, performance, or security conclusions.

## License

No license has been selected yet. Public visibility does not itself grant permission to reuse, modify, or redistribute the code.
