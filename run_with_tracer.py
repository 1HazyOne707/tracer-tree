import sys
import runpy
from pathlib import Path

sys.path.insert(0, str(Path.cwd()))

import tracer
tracer.start(project_name="trading_system")

if len(sys.argv) < 2:
    print("Usage: python3 run_with_tracer.py models/run_pipeline.py")
    sys.exit(1)

target_script = sys.argv[1]
sys.argv = [target_script] + sys.argv[2:]

try:
    runpy.run_path(target_script, run_name="__main__")
except SystemExit:
    tracer.stop()
    raise
except Exception:
    tracer.stop()
    raise

tracer.stop()
