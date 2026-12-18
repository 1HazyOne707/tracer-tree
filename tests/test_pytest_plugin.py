"""INTEGRATION_STATUS: pytest runtime events are validated in a child test process."""

import json
import os
import subprocess
import sys
from pathlib import Path


REPOSITORY_ROOT = Path(__file__).resolve().parents[1]


def test_pytest_plugin_tags_runtime_events_with_nodeid_and_outcome(tmp_path):
    sample = tmp_path / "test_sample.py"
    sample.write_text(
        "import threading\n"
        "def helper(value):\n"
        "    return value + 1\n"
        "\n"
        "def test_pass():\n"
        "    worker = threading.Thread(target=helper, args=(2,))\n"
        "    worker.start()\n"
        "    worker.join()\n"
        "    assert helper(2) == 3\n"
        "\n"
        "def test_fail():\n"
        "    assert helper(2) == 4\n",
        encoding="utf-8",
    )
    log_dir = tmp_path / "trace-output"
    env = os.environ.copy()
    env["PYTHONPATH"] = str(REPOSITORY_ROOT) + os.pathsep + env.get("PYTHONPATH", "")
    env["TRACER_TREE_LOG_DIR"] = str(log_dir)
    env["TRACER_TREE_PROJECT"] = "acme/sample"
    event_path = tmp_path / "github-event.json"
    event_path.write_text(json.dumps({
        "pull_request": {
            "head": {"sha": "a" * 40},
            "base": {"sha": "c" * 40},
        },
    }), encoding="utf-8")
    env["GITHUB_REPOSITORY"] = "acme/sample"
    env["GITHUB_SHA"] = "b" * 40
    env["GITHUB_EVENT_NAME"] = "pull_request"
    env["GITHUB_EVENT_PATH"] = str(event_path)
    env["GITHUB_RUN_ID"] = "12345"
    env["GITHUB_RUN_ATTEMPT"] = "1"
    env["GITHUB_WORKFLOW"] = "CI"
    env["GITHUB_JOB"] = "test"
    env["GITHUB_WORKSPACE"] = str(tmp_path)

    result = subprocess.run(
        [sys.executable, "-m", "pytest", "-p", "tracer_pytest_plugin", "-q", str(sample)],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )

    assert result.returncode == 1, result.stdout + result.stderr
    logs = list(log_dir.glob("*.jsonl"))
    assert len(logs) == 1
    assert logs[0].parent == log_dir
    events = [json.loads(line) for line in logs[0].read_text(encoding="utf-8").splitlines()]

    run_contexts = [
        event["payload"] for event in events
        if event.get("type") == "ci_run_context"
    ]
    assert len(run_contexts) == 1
    run_context = run_contexts[0]
    assert run_context["repository"] == "acme/sample"
    assert run_context["commit_sha"] == "a" * 40
    assert run_context["head_sha"] == "a" * 40
    assert run_context["tested_commit_sha"] == "b" * 40
    assert run_context["base_sha"] == "c" * 40
    assert run_context["event"] == "pull_request"
    assert run_context["run_id"] == "12345"
    assert run_context["run_attempt"] == "1"
    assert run_context["workflow"] == "CI"
    assert run_context["job"] == "test"
    assert run_context["workspace"] == str(tmp_path)
    assert run_context["test_id"] is None
    assert isinstance(run_context["thread_id"], int)

    outcomes = {
        event["payload"]["test_id"]: event["payload"]["outcome"]
        for event in events
        if event.get("type") == "pytest_test_end"
    }
    assert outcomes == {
        "test_sample.py::test_pass": "passed",
        "test_sample.py::test_fail": "failed",
    }

    calls = [event for event in events if event.get("type") == "call"]
    assert any(
        event["payload"].get("test_id") == "test_sample.py::test_pass"
        and event["payload"].get("function", "").endswith(".helper")
        for event in calls
    )
    assert any(
        event["payload"].get("test_id") == "test_sample.py::test_fail"
        and event["payload"].get("function", "").endswith(".helper")
        for event in calls
    )
    main_test_calls = [
        event for event in calls
        if event["payload"].get("test_id") == "test_sample.py::test_pass"
        and event["payload"].get("function", "").endswith(".test_pass")
    ]
    assert main_test_calls
    main_thread_id = main_test_calls[0]["payload"]["thread_id"]
    assert any(
        event["payload"].get("test_id") == "test_sample.py::test_pass"
        and event["payload"].get("function", "").endswith(".helper")
        and event["payload"].get("thread_id") != main_thread_id
        for event in calls
    )

    for event in events:
        if event.get("type") == "call":
            assert "args_preview" not in event["payload"]
        if event.get("type") == "return":
            assert "return_preview" not in event["payload"]


def test_should_trace_skips_frozen_standard_library_modules():
    import tracer

    assert tracer._should_trace("<frozen posixpath>") is False
    assert tracer._should_trace("<frozen _collections_abc>") is False
    assert tracer._should_trace(str(REPOSITORY_ROOT / "tracer_pytest_plugin.py")) is True
