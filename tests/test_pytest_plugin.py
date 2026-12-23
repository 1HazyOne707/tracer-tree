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

    assert all(event.get("schema_version") == "1.1" for event in events)
    calls = [event for event in events if event.get("type") == "call"]
    assert not any("tracer_pytest_plugin." in event["payload"].get("function", "") for event in calls)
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
    assert tracer._should_trace(str(REPOSITORY_ROOT / "tracer_pytest_plugin.py")) is False
    assert tracer._should_trace(str(REPOSITORY_ROOT / "test_application.py")) is True



def test_background_work_does_not_inherit_the_next_tests_identity(tmp_path, monkeypatch):
    # The tracer module may already be imported by another test; launch pytest unchanged.
    monkeypatch.setenv("TRACER_DISABLE_SUBPROCESS_INJECTION", "1")
    sample = tmp_path / "test_background.py"
    sample.write_text(
        "import threading\n"
        "started = threading.Event()\n"
        "release = threading.Event()\n"
        "def late_application_work():\n"
        "    return 42\n"
        "def worker():\n"
        "    started.set()\n"
        "    release.wait(5)\n"
        "    late_application_work()\n"
        "def test_first():\n"
        "    global background\n"
        "    background = threading.Thread(target=worker)\n"
        "    background.start()\n"
        "    assert started.wait(5)\n"
        "def test_second():\n"
        "    release.set()\n"
        "    background.join(5)\n"
        "    assert not background.is_alive()\n",
        encoding="utf-8",
    )
    env = os.environ.copy()
    env["PYTHONPATH"] = str(REPOSITORY_ROOT) + os.pathsep + env.get("PYTHONPATH", "")
    env["TRACER_TREE_LOG_DIR"] = str(tmp_path / "logs")
    result = subprocess.run(
        [sys.executable, "-m", "pytest", "-p", "tracer_pytest_plugin", "-q", str(sample)],
        cwd=tmp_path, env=env, capture_output=True, text=True, timeout=60,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    events = [json.loads(line) for log in (tmp_path / "logs").glob("*.jsonl")
              for line in log.read_text(encoding="utf-8").splitlines()]
    calls = [event["payload"] for event in events if event.get("type") == "call"]
    late_calls = [call for call in calls if call["function"].endswith(".late_application_work")]
    assert len(late_calls) == 1
    assert late_calls[0]["test_id"] is None
    assert any(call["function"].endswith(".worker")
               and call["test_id"] == "test_background.py::test_first" for call in calls)


def test_interrupted_protocol_does_not_report_pass_from_setup_alone(tmp_path):
    sample = tmp_path / "test_interrupted.py"
    sample.write_text(
        "def test_interrupted():\n"
        "    raise KeyboardInterrupt('controlled interruption')\n",
        encoding="utf-8",
    )
    env = os.environ.copy()
    env["PYTHONPATH"] = str(REPOSITORY_ROOT) + os.pathsep + env.get("PYTHONPATH", "")
    env["TRACER_TREE_LOG_DIR"] = str(tmp_path / "logs")
    result = subprocess.run(
        [sys.executable, "-m", "pytest", "-p", "tracer_pytest_plugin", "-q", str(sample)],
        cwd=tmp_path, env=env, capture_output=True, text=True, timeout=60,
    )
    assert result.returncode == 2, result.stdout + result.stderr
    events = [json.loads(line) for log in (tmp_path / "logs").glob("*.jsonl")
              for line in log.read_text(encoding="utf-8").splitlines()]
    ends = [event["payload"] for event in events if event.get("type") == "pytest_test_end"]
    assert len(ends) == 1
    assert ends[0]["reports"] == [{"phase": "setup", "outcome": "passed"}]
    assert ends[0]["outcome"] == "incomplete"


def test_interrupted_teardown_does_not_report_pass(tmp_path):
    sample = tmp_path / "test_teardown.py"
    sample.write_text(
        "import pytest\n"
        "@pytest.fixture\n"
        "def interrupted_teardown():\n"
        "    yield\n"
        "    raise KeyboardInterrupt('controlled teardown interruption')\n"
        "def test_interrupted(interrupted_teardown):\n"
        "    assert True\n",
        encoding="utf-8",
    )
    env = os.environ.copy()
    env["PYTHONPATH"] = str(REPOSITORY_ROOT) + os.pathsep + env.get("PYTHONPATH", "")
    env["TRACER_TREE_LOG_DIR"] = str(tmp_path / "logs")
    result = subprocess.run(
        [sys.executable, "-m", "pytest", "-p", "tracer_pytest_plugin", "-q", str(sample)],
        cwd=tmp_path, env=env, capture_output=True, text=True, timeout=60,
    )
    assert result.returncode == 2, result.stdout + result.stderr
    ends = [event["payload"] for log in (tmp_path / "logs").glob("*.jsonl")
            for line in log.read_text(encoding="utf-8").splitlines()
            if (event := json.loads(line)).get("type") == "pytest_test_end"]
    assert len(ends) == 1
    assert ends[0]["reports"] == [{"phase": "setup", "outcome": "passed"},
                                  {"phase": "call", "outcome": "passed"}]
    assert ends[0]["outcome"] == "incomplete"
