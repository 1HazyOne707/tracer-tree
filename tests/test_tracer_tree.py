import json
from pathlib import Path

import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import tracer_tree


def test_parse_all_logs_handles_relative_and_external_files(tmp_path):
    root = tmp_path / "project"
    root.mkdir()
    (root / "src").mkdir()
    (root / "src" / "example.py").write_text("print('hi')\n")

    log_dir = tmp_path / "logs"
    log_dir.mkdir()
    log_path = log_dir / "trace.jsonl"
    log_path.write_text(
        json.dumps(
            {
                "type": "call",
                "payload": {"file": str(root / "src" / "example.py")},
            }
        )
        + "\n"
        + json.dumps(
            {
                "type": "call",
                "payload": {"file": "/usr/local/lib/python3.11/site-packages/foo.py"},
            }
        )
        + "\n"
        + json.dumps(
            {
                "type": "call",
                "payload": {"file": "src/other.py"},
            }
        )
        + "\n"
    )

    executed = tracer_tree.parse_all_logs(log_dir, root)

    assert str(root / "src" / "example.py") in executed
    assert str(root / "src" / "other.py") not in executed


def test_parse_log_summary_tracks_imports_and_counts(tmp_path):
    root = tmp_path / "project"
    root.mkdir()
    (root / "src").mkdir()
    (root / "src" / "example.py").write_text("print('hi')\n")
    (root / "src" / "helper.py").write_text("print('helper')\n")

    log_dir = tmp_path / "logs"
    log_dir.mkdir()
    log_path = log_dir / "trace.jsonl"
    log_path.write_text(
        json.dumps(
            {
                "type": "call",
                "payload": {"file": str(root / "src" / "example.py")},
            }
        )
        + "\n"
        + json.dumps(
            {
                "type": "call",
                "payload": {"file": str(root / "src" / "example.py")},
            }
        )
        + "\n"
        + json.dumps(
            {
                "type": "import",
                "payload": {"module": "src.helper"},
            }
        )
        + "\n"
    )

    summary = tracer_tree.parse_log_summary(log_dir, root)

    assert str(root / "src" / "example.py") in summary["executed_files"]
    assert str(root / "src" / "helper.py") in summary["imported_files"]
    assert summary["call_counts"][str(root / "src" / "example.py")] == 2
    assert summary["import_counts"][str(root / "src" / "helper.py")] == 1


def test_get_hot_paths_ranks_repeated_files(tmp_path):
    root = tmp_path / "project"
    root.mkdir()
    (root / "src").mkdir()
    (root / "src" / "example.py").write_text("print('hi')\n")
    (root / "src" / "helper.py").write_text("print('helper')\n")

    log_dir = tmp_path / "logs"
    log_dir.mkdir()
    log_path = log_dir / "trace.jsonl"
    log_path.write_text(
        json.dumps({"type": "call", "payload": {"file": str(root / "src" / "example.py")}})
        + "\n"
        + json.dumps({"type": "call", "payload": {"file": str(root / "src" / "example.py")}})
        + "\n"
        + json.dumps({"type": "call", "payload": {"file": str(root / "src" / "helper.py")}})
        + "\n"
    )

    summary = tracer_tree.parse_log_summary(log_dir, root)
    hot_paths = tracer_tree.get_hot_paths(summary["call_counts"], root)

    assert hot_paths[0][0] == "src/example.py"
    assert hot_paths[0][1] == 2
