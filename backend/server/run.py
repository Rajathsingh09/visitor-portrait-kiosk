"""Start the loopback API and Next.js frontend from one command."""
import argparse
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path
from backend.config.environment import PROJECT_ROOT, port


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--production", action="store_true", help="Serve the already built Next.js bundle.")
    args = parser.parse_args()
    root = PROJECT_ROOT
    frontend = root / 'frontend'
    node = shutil.which("node")
    next_cli = frontend / "node_modules" / "next" / "dist" / "bin" / "next"
    if node is None or not next_cli.is_file():
        parser.exit(1, "Install Node.js and run npm ci in frontend first.\n")
    api_port, web_port = port('KIOSK_API_PORT', 8801), port('KIOSK_WEB_PORT', 8800)
    environment = {**os.environ, "NEXT_TELEMETRY_DISABLED": "1",
                   'KIOSK_API_ORIGIN': f'http://127.0.0.1:{api_port}'}
    commands = (
        ([sys.executable, "-m", "uvicorn", "backend.server.api:app", "--host", "127.0.0.1", "--port", str(api_port)], root),
        ([node, str(next_cli), "start" if args.production else "dev", "--hostname", "127.0.0.1", "--port", str(web_port)], frontend),
    )
    processes = []
    try:
        for command, directory in commands:
            child_environment = environment if directory == root else {
                key: value for key, value in environment.items()
                if key not in ('GEMINI_API_KEY', 'GOOGLE_API_KEY', 'OPENAI_API_KEY')
            }
            processes.append(subprocess.Popen(command, cwd=directory, env=child_environment))
        print(f'Visitor Kiosk · http://127.0.0.1:{web_port}', flush=True)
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
