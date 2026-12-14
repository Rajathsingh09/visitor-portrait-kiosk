"""Start the loopback API and Next.js frontend from one command."""
import argparse
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--production", action="store_true", help="Serve the already built Next.js bundle.")
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    frontend = root / "kiosk" / "frontend"
    node = shutil.which("node")
    next_cli = frontend / "node_modules" / "next" / "dist" / "bin" / "next"
    if node is None or not next_cli.is_file():
        parser.exit(1, "Install Node.js and run npm ci in kiosk/frontend first.\n")
    environment = {**os.environ, "NEXT_TELEMETRY_DISABLED": "1"}
    commands = (
        ([sys.executable, "-m", "uvicorn", "kiosk.api:app", "--host", "127.0.0.1", "--port", "8791"], root),
        ([node, str(next_cli), "start" if args.production else "dev", "--hostname", "127.0.0.1", "--port", "8790"], frontend),
    )
    processes = []
    try:
        for command, directory in commands:
            processes.append(subprocess.Popen(command, cwd=directory, env=environment))
        print("Visitor Kiosk · http://127.0.0.1:8790", flush=True)
        while all(process.poll() is None for process in processes):
            time.sleep(.3)
        return next((process.returncode for process in processes if process.returncode is not None), 1) or 1
    except KeyboardInterrupt:
        return 0
    finally:
        for process in processes:
            if process.poll() is None:
                process.terminate()
        for process in processes:
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()


if __name__ == "__main__":
    raise SystemExit(main())
