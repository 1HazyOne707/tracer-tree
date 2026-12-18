# Tracer Tree runtime event schema

**Status:** IMPLEMENTED; CI PASSED ON PR HEAD 1517a287ca5bb26aa114a821f7610e35dbd71975  
**Schema version:** `1.0`  
**Producer:** `tracer.py` and opt-in `tracer_pytest_plugin.py`

## CI provenance

The plugin emits a `ci_run_context` event when the GitHub Actions environment is available. It records repository, run ID/attempt, event name, workspace, and two distinct commit identities:

- `head_sha` / `commit_sha`: the source-branch commit. For pull-request events this comes from `github.event.pull_request.head.sha`.
- `tested_commit_sha`: `GITHUB_SHA`, the commit checked out by the workflow. For pull-request workflows this can be the synthetic merge commit and can differ from the PR head SHA.
- `base_sha`: the PR base commit when available.

For push and workflow-dispatch events, `head_sha` and `tested_commit_sha` normally match. If a pull-request event payload is unavailable, the plugin omits the CI context rather than incorrectly treating the merge SHA as the PR head SHA.

## Test identity

The pytest plugin emits:

- `pytest_test_start`: `payload.test_id` is the exact pytest node ID.
- `pytest_test_end`: the same ID, final observed outcome (`passed`, `failed`, `skipped`, or `incomplete`), and phase reports.
- `call` / `return`: runtime function observations with `payload.test_id`, `call_id`, `parent_call_id`, source file and function-entry line, duration on return, and thread ID.
- `import`, `file_read`, `file_write`, and `file_open`: supporting observations. These may be process-level rather than unique to a single test (for example, a module's first import may happen during collection).

Every event has top-level `schema_version: "1.0"`. The pytest plugin suppresses `args_preview` and `return_preview`. It sets the active test identity for the pytest worker process, so calls from threads executing during that test inherit the ID. A long-lived background thread that continues after a test boundary can be associated with whichever test is active when it next executes; treat those events as ambiguous. Each worker process writes a PID-suffixed log. Subprocess auto-injection is disabled in pytest plugin mode; child processes not independently instrumented do not produce test-attributed events.

## Evidence limitations

- The trace records function calls, not every executed line or branch.
- The line on a call event is the function-entry line, not a per-line coverage record.
- A failing outcome associates observations with a test execution; it does not prove any observed call caused the failure.
- Calls in child processes are not captured by this plugin mode.
- Filesystem paths, function names, import names, and project identifiers remain in logs. Treat artifacts as potentially sensitive.
- Tests that abort the Python process before pytest's reporting hooks complete may end with an `incomplete` test outcome.

Consumers must reject malformed JSONL, unknown schema versions, missing test IDs for test-scoped call evidence, and records whose repository/commit/run identity cannot be independently established. A trace log by itself does not prove which repository commit was tested; the CI artifact/run metadata must supply that link.
