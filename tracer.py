import sys
import os
import json
import time
import builtins
import threading
import subprocess
from pathlib import Path
from datetime import datetime
from collections import defaultdict

_PROJECT_NAME = "untitled"
_LOG_FILE = None
_LOG_HANDLE = None
_LOCK = threading.Lock()
_CALL_STACK = []
_CALL_COUNTS = defaultdict(int)
_CALL_DURATIONS = defaultdict(float)
_IMPORTS = set()
_FILES_READ = set()
_FILES_WRITTEN = set()
_FILES_OPENED = defaultdict(int)
_FUNCTIONS_CALLED = set()
_CALL_SEQUENCE = 0

_IGNORE_PATHS = ["/usr/", "/usr/local/", "/lib/", "/opt/", "/etc/", "site-packages", "dist-packages", "tracer.py", "__pycache__", ".pyc", "frozen importlib", "frozen zipimport", "zipimport", "pkgutil"]

def _should_trace(filename):
    if filename is None:
        return False
    f = filename.lower()
    for ign in _IGNORE_PATHS:
        if ign in f:
            return False
    return True

def _current_caller():
    if _CALL_STACK:
        return _CALL_STACK[-1]["function"]
    return "<module>"

_original_open = builtins.open

def _patched_open(file, mode="r", *args, **kwargs):
    result = _original_open(file, mode, *args, **kwargs)
    try:
        path = str(Path(file).resolve())
    except Exception:
        path = str(file)
    _FILES_OPENED[path] += 1
    if any(m in str(mode) for m in ("r", "R")):
        _FILES_READ.add(path)
        event = "file_read"
    elif any(m in str(mode) for m in ("w", "a", "x", "+")):
        _FILES_WRITTEN.add(path)
        event = "file_write"
    else:
        event = "file_open"
    if _LOG_HANDLE:
        entry = {
            "ts": time.time(),
            "dt": datetime.now().isoformat(),
            "type": event,
            "project": _PROJECT_NAME,
            "thread": threading.current_thread().name,
            "payload": {"path": path, "mode": str(mode), "caller": _current_caller()}
        }
        with _LOCK:
            _LOG_HANDLE.write(json.dumps(entry, default=str) + "\n")
            _LOG_HANDLE.flush()
    return result

_original_import = builtins.__import__

def _patched_import(name, globals=None, locals=None, fromlist=(), level=0):
    result = _original_import(name, globals, locals, fromlist, level)
    top = name.split(".")[0]
    if top not in _IMPORTS:
        _IMPORTS.add(top)
        if _LOG_HANDLE:
            entry = {
                "ts": time.time(),
                "dt": datetime.now().isoformat(),
                "type": "import",
                "project": _PROJECT_NAME,
                "thread": threading.current_thread().name,
                "payload": {"module": name, "top_level": top, "caller": _current_caller()}
            }
            with _LOCK:
                _LOG_HANDLE.write(json.dumps(entry, default=str) + "\n")
                _LOG_HANDLE.flush()
    return result

def _tracer(frame, event, arg):
    global _CALL_SEQUENCE

    filename = frame.f_code.co_filename
    func_name = frame.f_code.co_name
    lineno = frame.f_lineno

    if not _should_trace(filename):
        return _tracer

    module_name = frame.f_globals.get("__name__", "<unknown>")
    full_name = f"{module_name}.{func_name}"

    if event == "call":
        _FUNCTIONS_CALLED.add(full_name)
        _CALL_COUNTS[full_name] += 1

        _CALL_SEQUENCE += 1
        call_id = _CALL_SEQUENCE
        parent_call_id = _CALL_STACK[-1]["call_id"] if _CALL_STACK else None

        call_info = {
            "call_id": call_id,
            "parent_call_id": parent_call_id,
            "function": full_name,
            "file": filename,
            "line": lineno,
            "start": time.time(),
        }

        _CALL_STACK.append(call_info)

        if _LOG_HANDLE:
            local_vars = dict(frame.f_locals)
            argcount = frame.f_code.co_argcount
            varnames = frame.f_code.co_varnames[:argcount]
            params = {
                k: local_vars.get(k)
                for k in varnames
                if k in local_vars
            }

            parts = []
            for k, v in params.items():
                try:
                    parts.append(f"{k}={repr(v)[:40]}")
                except Exception:
                    pass

            arg_preview = ", ".join(parts)[:80]

            entry = {
                "ts": time.time(),
                "dt": datetime.now().isoformat(),
                "type": "call",
                "project": _PROJECT_NAME,
                "thread": threading.current_thread().name,
                "payload": {
                    "call_id": call_id,
                    "parent_call_id": parent_call_id,
                    "function": full_name,
                    "file": filename,
                    "line": lineno,
                    "depth": len(_CALL_STACK) - 1,
                    "args_preview": arg_preview
                }
            }

            with _LOCK:
                _LOG_HANDLE.write(
                    json.dumps(entry, default=str) + "\n"
                )
                _LOG_HANDLE.flush()

    elif event == "return":
        if _CALL_STACK:
            call_info = _CALL_STACK.pop()

            start = call_info["start"]
            duration = time.time() - start

            _CALL_DURATIONS[full_name] += duration

            if _LOG_HANDLE:
                try:
                    ret = repr(arg)[:60]
                except Exception:
                    ret = "<unrepresentable>"

                entry = {
                    "ts": time.time(),
                    "dt": datetime.now().isoformat(),
                    "type": "return",
                    "project": _PROJECT_NAME,
                    "thread": threading.current_thread().name,
                    "payload": {
                        "call_id": call_info["call_id"],
                        "parent_call_id": call_info["parent_call_id"],
                        "function": full_name,
                        "duration_ms": round(duration * 1000, 3),
                        "return_preview": ret,
                        "depth": len(_CALL_STACK)
                    }
                }

                with _LOCK:
                    _LOG_HANDLE.write(
                        json.dumps(entry, default=str) + "\n"
                    )
                    _LOG_HANDLE.flush()

    return _tracer

# Subprocess child process tracing
_original_subprocess_run = subprocess.run
_original_subprocess_popen_init = subprocess.Popen.__init__
_cwd = str(Path.cwd())

def _inject(cmd_list):
    if not isinstance(cmd_list, list) or len(cmd_list) < 2:
        return cmd_list
    if cmd_list[1] == "-c" and isinstance(cmd_list[2] if len(cmd_list) > 2 else None, str) and "TRACER_AUTO_START" in (cmd_list[2] if len(cmd_list) > 2 else ""):
        return cmd_list  # already injected, don't double-wrap
    if cmd_list[1] == "-c" and isinstance(cmd_list[2] if len(cmd_list) > 2 else None, str) and "TRACER_AUTO_START" in (cmd_list[2] if len(cmd_list) > 2 else ""):
        return cmd_list  # already injected, don't double-wrap
    exe = cmd_list[0]
    if not (exe.endswith("python") or exe.endswith("python3") or "python" in exe):
        return cmd_list
    bootstrap = (
        f'import sys; sys.path.insert(0, "{_cwd}"); '
        f'import os; os.environ["TRACER_AUTO_START"] = "1"; '
        f'os.environ["TRACER_PROJECT"] = "{_PROJECT_NAME}"; '
        f'import tracer; '
    )
    if len(cmd_list) >= 3 and cmd_list[1] == "-m":
        module = cmd_list[2]
        rest = cmd_list[3:]
        return [exe, "-c", bootstrap + f'import sys; sys.argv = ["-m", "{module}"]; import runpy; runpy.run_module("{module}", run_name="__main__")'] + rest
    script = cmd_list[1]
    script_dir = str(Path(script).parent)
    rest = cmd_list[2:]
    return [exe, "-c", bootstrap + f'import sys; sys.path.insert(0, "{script_dir}"); sys.argv = ["{script}"]; import runpy; runpy.run_path("{script}", run_name="__main__")'] + rest

def _patched_subprocess_run(*args, **kwargs):
    cmd = args[0] if args else []
    if isinstance(cmd, list):
        cmd = _inject(cmd)
    return _original_subprocess_run(cmd, *args[1:], **kwargs)

def _patched_popen_init(self, *args, **kwargs):
    cmd = args[0] if args else []
    if isinstance(cmd, list):
        cmd = _inject(cmd)
    return _original_subprocess_popen_init(self, cmd, *args[1:], **kwargs)

subprocess.run = _patched_subprocess_run
subprocess.Popen.__init__ = _patched_popen_init

def start(project_name="untitled", log_dir="tracer_logs"):
    global _PROJECT_NAME, _LOG_FILE, _LOG_HANDLE
    _PROJECT_NAME = project_name
    log_path = Path(log_dir)
    log_path.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    _LOG_FILE = log_path / f"{project_name}_{timestamp}.jsonl"
    _LOG_HANDLE = open(_LOG_FILE, "w", buffering=1)
    builtins.open = _patched_open
    builtins.__import__ = _patched_import
    sys.settrace(_tracer)
    threading.settrace(_tracer)
    _emit("tracer_start", {
        "log_file": str(_LOG_FILE),
        "pid": os.getpid(),
        "cwd": str(Path.cwd()),
    })
    print(f"[TRACER] Started logging to {_LOG_FILE}")

def _emit(event_type, payload):
    global _LOG_HANDLE
    if _LOG_HANDLE is None:
        return
    entry = {
        "ts": time.time(),
        "dt": datetime.now().isoformat(),
        "type": event_type,
        "project": _PROJECT_NAME,
        "thread": threading.current_thread().name,
        "payload": payload,
    }
    with _LOCK:
        _LOG_HANDLE.write(json.dumps(entry, default=str) + "\n")
        _LOG_HANDLE.flush()

def stop():
    global _LOG_HANDLE

    if _LOG_HANDLE is None:
        return

    sys.settrace(None)
    threading.settrace(None)
    builtins.open = _original_open
    builtins.__import__ = _original_import
    written_not_read = _FILES_WRITTEN - _FILES_READ
    read_not_written = _FILES_READ - _FILES_WRITTEN
    if _LOG_HANDLE:
        _LOG_HANDLE.write(json.dumps({"type": "summary_calls", "payload": dict(_CALL_COUNTS)}, default=str) + "\n")
        _LOG_HANDLE.write(json.dumps({"type": "summary_durations", "payload": {k: round(v * 1000, 3) for k, v in _CALL_DURATIONS.items()}}, default=str) + "\n")
        _LOG_HANDLE.write(json.dumps({"type": "summary_files_read", "payload": sorted(_FILES_READ)}, default=str) + "\n")
        _LOG_HANDLE.write(json.dumps({"type": "summary_files_written", "payload": sorted(_FILES_WRITTEN)}, default=str) + "\n")
        _LOG_HANDLE.write(json.dumps({"type": "anomaly_written_not_read", "payload": sorted(written_not_read)}, default=str) + "\n")
        _LOG_HANDLE.write(json.dumps({"type": "anomaly_read_not_written", "payload": sorted(read_not_written)}, default=str) + "\n")
        _LOG_HANDLE.close()
        _LOG_HANDLE = None
    print("\n" + "=" * 60)
    print("TRACER SUMMARY")
    print("=" * 60)
    print(f"Log file: {_LOG_FILE}")
    print(f"Total unique functions called: {len(_FUNCTIONS_CALLED)}")
    print(f"Total function calls: {sum(_CALL_COUNTS.values())}")
    print(f"Unique imports: {len(_IMPORTS)}")
    print(f"Files read: {len(_FILES_READ)}")
    print(f"Files written: {len(_FILES_WRITTEN)}")
    if written_not_read:
        print(f"\n⚠️  FILES WRITTEN BUT NEVER READ ({len(written_not_read)}):")
        for f in sorted(written_not_read)[:10]:
            print(f"   - {f}")
        if len(written_not_read) > 10:
            print(f"   ... and {len(written_not_read) - 10} more")
    if read_not_written:
        print(f"\n📖 FILES READ BUT NEVER WRITTEN ({len(read_not_written)}):")
        for f in sorted(read_not_written)[:10]:
            print(f"   - {f}")
        if len(read_not_written) > 10:
            print(f"   ... and {len(read_not_written) - 10} more")
    sorted_durations = sorted(_CALL_DURATIONS.items(), key=lambda x: x[1], reverse=True)
    if sorted_durations:
        print("\n⏱️  TOP 10 SLOWEST FUNCTIONS (total ms):")
        for name, dur in sorted_durations[:10]:
            calls = _CALL_COUNTS[name]
            avg = (dur / calls * 1000) if calls else 0
            print(f"   {name}: {dur * 1000:.1f}ms total ({calls} calls, {avg:.2f}ms avg)")
    print("=" * 60)

import atexit
atexit.register(stop)

if os.environ.get("TRACER_AUTO_START") == "1" and _LOG_HANDLE is None:
    start(project_name=os.environ.get("TRACER_PROJECT", "trading_system"))
