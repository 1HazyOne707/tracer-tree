# Tracer Tree runtime event schema

**Status:** IMPLEMENTED; SEE PR #29 FOR CURRENT CI  
**Schema version:** `1.1`  
**Producer:** `tracer.py` and opt-in `tracer_pytest_plugin.py`

## CI provenance

The plugin emits a `ci_run_context` event when the GitHub Actions environment is available. It records repository, run ID/attempt, event name, workspace, and two distinct commit identities:

- `head_sha` / `commit_sha`: the source-branch commit. For pull-request events this comes from `github.event.pull_request.head.sha`.
- `tested_commit_sha`: `GITHUB_SHA`, the commit checked out by the workflow. For pull-request workflows this can be the synthetic merge commit and can differ from the PR head SHA.
- `base_sha`: the PR base commit when available.

The tested SHA is the CI environment claim, not independent checkout verification; consumers must corroborate it with the job checkout record. For push and workflow-dispatch events, `head_sha` and `tested_commit_sha` normally match. If a pull-request event payload is unavailable, the plugin omits the CI context rather than incorrectly treating the merge SHA as the PR head SHA.

## Test identity

The pytest plugin emits:

- `pytest_test_start`: `payload.test_id` is the exact pytest node ID.
- `pytest_test_end`: the same ID, final observed outcome (`passed`, `failed`, `skipped`, or `incomplete`), and phase reports.
- `call` / `return`: runtime function observations with `payload.test_id`, `call_id`, `parent_call_id`, source file and function-entry line, duration on return, and thread ID.
- `import`, `file_read`, `file_write`, and `file_open`: supporting observations. These may be process-level rather than unique to a single test (for example, a module's first import may happen during collection).

Every event has top-level `schema_version: "1.1"`. The pytest plugin suppresses `args_preview` and `return_preview`. Threads started in a test inherit that test's execution context; asyncio tasks inherit their originating context. Closing a test invalidates its context, so late work is unassigned and cannot acquire the next test's ID. Work on pre-existing or reused worker threads without a propagated context is unassigned. The tracer and its pytest plugin are excluded from target call observations. Each worker process writes a PID-suffixed log. Subprocess auto-injection is disabled in pytest plugin mode; child processes not independently instrumented do not produce test-attributed events.

## Evidence limitations

- The trace records function calls, not every executed line or branch.
- The line on a call event is the function-entry line, not a per-line coverage record.
- A failing outcome associates observations with a test execution; it does not prove any observed call caused the failure.
- Calls in child processes are not captured by this plugin mode.
- Filesystem paths, function names, import names, and project identifiers remain in logs. Treat artifacts as potentially sensitive.
- Tests that abort the Python process before pytest's reporting hooks complete may end with an `incomplete` test outcome.

Consumers must reject malformed JSONL, unknown schema versions, missing test IDs for test-scoped call evidence, and records whose repository/commit/run identity cannot be independently established. A trace log by itself does not prove which repository commit was tested; the CI artifact/run metadata must supply that link.
