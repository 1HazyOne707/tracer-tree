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
    env["TRACER_TREE_PROJECT"] = "pytest-plugin-test"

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
    events = [json.loads(line) for line in logs[0].read_text(encoding="utf-8").splitlines()]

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
