#!/usr/bin/env python3
"""Core systems in the console, in a real browser: a system, an account, its activity, a fault.
Pictures go to $LLMSIM_SHOTS (default: a temp folder, printed at the end).
Needs Node and Playwright for Node; without them it says it skipped and passes.

    NODE_PATH=/path/to/node_modules python3 tests/test_core_systems_page.py
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from kit import Sim  # noqa: E402


def main():
    node = shutil.which("node")
    if not node or subprocess.run([node, "-e", "require.resolve('playwright')"], capture_output=True).returncode:
        print("Core systems in a browser\n  skip  Node or Playwright for Node was not found\n\n0 passed, 0 failed")
        return 0
    shots = os.environ.get("LLMSIM_SHOTS") or tempfile.mkdtemp(prefix="llmsim-look-")
    sim = Sim()
    try:
        sim.start()
        done = subprocess.run([node, os.path.join(HERE, "ui", "core_systems.cjs"), json.dumps({"base": sim.base, "shots": shots})], timeout=300)
    finally:
        sim.stop()
    print("pictures: " + shots)
    return done.returncode


if __name__ == "__main__":
    sys.exit(main())
