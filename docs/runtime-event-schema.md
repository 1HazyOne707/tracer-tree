# Tracer Tree runtime event schema

**Status:** IMPLEMENTED; CI validation pending  
**Schema version:** `1.0`  
**Producer:** `tracer.py` and opt-in `tracer_pytest_plugin.py`

## Test identity

The pytest plugin emits:

- `pytest_test_start`: `payload.test_id` is the exact pytest node ID.
- `pytest_test_end`: the same ID, final observed outcome (`passed`, `failed`, `skipped`, or `incomplete`), and phase reports.
- `call` / `return`: runtime function observations with `payload.test_id`, `call_id`, `parent_call_id`, source file and function-entry line, duration on return, and thread ID.
- `import`, `file_read`, `file_write`, and `file_open`: supporting observations. These may be process-level rather than unique to a single test (for example, a module's first import may happen during collection).

Every event has top-level `schema_version: "1.0"`. The pytest plugin suppresses `args_preview` and `return_preview`. It sets the active test identity for the pytest worker process, so calls from threads created during that test inherit the ID. Each worker process writes a PID-suffixed log. Subprocess auto-injection is disabled in pytest plugin mode; child processes not independently instrumented do not produce test-attributed events.

## Evidence limitations

- The trace records function calls, not every executed line or branch.
- The line on a call event is the function-entry line, not a per-line coverage record.
- A failing outcome associates observations with a test execution; it does not prove any observed call caused the failure.
- Calls in child processes are not captured by this plugin mode.
- Filesystem paths, function names, import names, and project identifiers remain in logs. Treat artifacts as potentially sensitive.
- Tests that abort the Python process before pytest's reporting hooks complete may end with an `incomplete` test outcome.

Consumers must reject malformed JSONL, unknown schema versions, missing test IDs for test-scoped call evidence, and records whose repository/commit/run identity cannot be independently established. A trace log by itself does not prove which repository commit was tested; the CI artifact/run metadata must supply that link.
